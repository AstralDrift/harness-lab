"""Verify the recorded runtime and reconcile calls before comparing awl attempts."""
import argparse
import json
from pathlib import Path

from measure import measure
from score import read_list

ROOT = Path(__file__).resolve().parents[1]


def verify_start(events, sha):
    starts = [e for e in events if e.get("awl") == "start"]
    if len(starts) != 1:
        raise ValueError(f"expected one start, found {len(starts)}")
    event = starts[0]
    expected = dict(sandbox="off", mode="auto", model="muse-glimmer-1.5", commit=sha)
    for key, value in expected.items():
        if event.get(key) != value:
            raise ValueError(f"{key} expected {value}, got {event.get(key)}")
    return event


def audit(job, stage, sha):
    tasks = read_list(ROOT / "tasks" / (stage + ".txt"))
    rows = measure(job, stage)
    if set(rows) != set(tasks):
        raise ValueError("task coverage mismatch")
    for result in (ROOT / "jobs" / job).glob("*/result.json"):
        sessions = result.parent.glob("agent/state/awl/sessions/*.jsonl")
        try:
            start = verify_start((json.loads(line) for p in sessions for line in p.read_text().splitlines()
                          if line.strip()), sha)
        except ValueError as exc:
            raise ValueError(f"{result.parent.name}: {exc}") from exc
        rows[json.loads(result.read_text())["task_name"].split("/")[-1]]["system_bytes"] = start.get("system_bytes")
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job")
    parser.add_argument("sha", help="short commit as printed by awl --version")
    args = parser.parse_args()
    stage = args.job.split("-glimmer-")[0]
    if stage not in ("wide10", "wide20", "focus4", "smoke", "confirm", "heldout", "deepswe-sample"):
        parser.error("unknown task list")
    print(json.dumps(audit(args.job, stage, args.sha), indent=2))
