"""Attribute metered requests for a single-attempt, serial awl job."""

import datetime
import json
import sys
from pathlib import Path

from score import load_job, read_list

lab = Path(__file__).resolve().parents[1]


def after_timeout(data, records, sessions):
    if (data.get("exception_info") or {}).get("exception_type") != "AgentTimeoutError":
        return []
    end = datetime.datetime.fromisoformat(
        data["agent_execution"]["finished_at"]
    ).timestamp()
    finish = datetime.datetime.fromisoformat(data["finished_at"]).timestamp()
    starts = [
        datetime.datetime.fromisoformat(e["t"]).timestamp()
        for e in sessions
        if e.get("awl") == "request"
    ]
    # Match each request at most once. Unmatched traffic must fail reconciliation.
    late = []
    for row in sorted(records, key=lambda r: r["t0"]):
        if not end < row["t0"] <= finish or not starts:
            continue
        nearest = min(starts, key=lambda t: abs(t - row["t0"]))
        if abs(nearest - row["t0"]) < 1:
            starts.remove(nearest)
            late.append(row)
    return late


def unrecovered(calls):
    """A failed request is measured and counted when a later call in the same trial was answered."""
    return bool(calls) and calls[-1]["status"] != 200


def measure(job, stage):
    p = lab / "jobs" / job
    tasks = read_list(lab / "tasks" / (stage + ".txt"))
    j = load_job(p, proxy_dir=lab / "jobs/proxy")
    if not j.ranked(tasks) or len(j.attempts) != len(tasks) or not j.proxy_rows:
        raise ValueError("coverage gap")
    if j.discarded_rows:
        raise ValueError("requests outside every trial")
    rows = {}
    seen = set()
    for f in p.glob("*/result.json"):
        data = json.loads(f.read_text())
        task = data["task_name"].split("/")[-1]
        if task not in tasks or task in rows:
            raise ValueError("unexpected attempt")
        t = data["agent_execution"]
        start, end = [
            datetime.datetime.fromisoformat(t[k]).timestamp()
            for k in ("started_at", "finished_at")
        ]
        calls = [r for r in j.proxy_rows if start <= r["t0"] <= end]
        sessions = [
            json.loads(line)
            for session in f.parent.glob("agent/state/awl/sessions/*.jsonl")
            for line in session.read_text().splitlines()
            if line.strip()
        ]
        late = after_timeout(data, j.proxy_rows, sessions)
        if not calls:
            raise ValueError("no in-window request")
        calls += late
        for call in calls:
            if id(call) in seen:
                raise ValueError("overlapping attribution")
            seen.add(id(call))
        if unrecovered(sorted(calls, key=lambda r: r["t0"])) or any(
            r["sent"].get("reasoning_effort") != "xhigh" for r in calls
        ):
            raise ValueError("request issue")
        events = sum(e.get("awl") == "repeat" for e in sessions)
        rows[task] = dict(
            late_calls=len(late),
            late_seconds=round(sum(r["model_s"] for r in late), 3),
            passed=j.task_scores()[task],
            calls=len(calls),
            failed_calls=sum(r["status"] != 200 for r in calls),
            seconds=round(sum(r["model_s"] for r in calls), 2),
            output=sum(r["completion_tokens"] for r in calls),
            estimated=any(r.get("completion_estimated") for r in calls),
            cuts=sum(r["cut"] for r in calls),
            repeat_events=events,
        )
    if sum(r["calls"] for r in rows.values()) != len(j.proxy_rows):
        raise ValueError("unassigned requests")
    return rows


if __name__ == "__main__":
    print(json.dumps(measure(*sys.argv[1:]), indent=1))
