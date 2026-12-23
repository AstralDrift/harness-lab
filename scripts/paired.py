"""Read-only task matrix and paired counts for a serial benchmark batch."""
import argparse
import json
import subprocess
import time
from pathlib import Path

from score import cpu_warning, load_job, read_list

ROOT = Path(__file__).resolve().parents[1]


def result(job, task):
    attempts = job.attempts.get(task, [])
    if job.unscored.get(task) or len(attempts) > 1:
        return "gap"
    if not attempts:
        return "-"
    return "pass" if attempts[0][0] else "miss"


def split(rows, reference):
    counts = {"win": [], "loss": [], "both pass": [], "both miss": []}
    for task, row in rows.items():
        a, b = row["awl"], row[reference]
        if {a, b} - {"pass", "miss"}:
            continue
        key = "both " + a if a == b else ("win" if a == "pass" else "loss")
        counts[key].append(task)
    return counts


def report(stage, tag):
    out = ROOT / "scorecard/filled" / f"{stage}-{tag}"
    tasks = read_list(out / "tasks.txt")
    agents = read_list(out / "agents.txt") if (out / "agents.txt").exists() else ["pi", "oppi", "goose", "awl"]
    jobs = {a: load_job(ROOT / "jobs" / f"{stage}-glimmer-{a}-{tag}",
                        proxy_dir=ROOT / "jobs/proxy") for a in agents}
    rows = {t: {a: result(job, t) for a, job in jobs.items()} for t in tasks}
    status = (out / "status").read_text().splitlines()
    unit = (out / "unit").read_text().strip() if (out / "unit").exists() else f"hlab-{stage}-{tag}"
    try:
        state = subprocess.run(["systemctl", "--user", "is-active", "--", unit],
                               capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        state = ""
    done = sum(v != "-" for row in rows.values() for v in row.values())
    print(f"{done}/{len(tasks)*len(agents)} finished   {state or 'service unknown'}   {time.strftime('%H:%M:%S')}")
    if (out / "cpu-note.txt").exists():
        print((out / "cpu-note.txt").read_text().strip())
    if warning := cpu_warning(list(jobs.values())):
        print(warning)
    for agent, job in jobs.items():
        if not status or not status[-1].endswith("starting " + agent) or state != "active":
            continue
        path = ROOT / "jobs" / job.name
        active = [(f.stat().st_mtime, f.parent.name.split("__")[0])
                  for f in path.glob("*__*/config.json") if not (f.parent / "result.json").exists()]
        if active:
            started, task = max(active)
            if rows.get(task, {}).get(agent) == "-":
                rows[task][agent] = "RUN"
            elapsed = max(0, int(time.time() - started))
            print(f"Running {agent} / {task}   trial elapsed {elapsed//60}m {elapsed%60:02}s")
            if job.proxy_rows:
                last = job.proxy_rows[-1]
                age = max(0, int(time.time() - last["t0"] - last["model_s"]))
                print(f"Last proxy reply {age//60}m {age%60:02}s ago (HTTP {last['status']})")
    print(f"{stage} / {tag}    - pending    gap unscored or multiple attempts")
    print(f"{'Task':<31}" + "".join(f"{a:>7}" for a in agents))
    for t, row in rows.items():
        print(f"{t:<31}" + "".join(f"{v:>7}" for v in row.values()))
    for a in agents:
        for t in tasks:
            if rows[t][a] == "gap":
                print(a, t, ", ".join(jobs[a].unscored.get(t, [])) or "multiple attempts")
    if "awl" not in agents or len(agents) < 2:
        return
    print("\nAwl paired comparisons on shared, scored tasks")
    for ref in agents:
        if ref == "awl":
            continue
        counts = split(rows, ref)
        print(f"{ref:>6}   " + "   ".join(f"{k} {len(v)}" for k, v in counts.items()))
        for k in ("win", "loss"):
            if counts[k]:
                print(f"         {k}: " + ", ".join(counts[k]))
    print("Review disagreements in both directions. One attempt cannot measure repeatability.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("stage", choices=["wide10", "wide20"], nargs="?", default="wide20")
    args = parser.parse_intermixed_args()
    try:
        report(args.stage, args.tag)
    except json.JSONDecodeError:
        raise SystemExit("Result or proxy log is being written. Refresh the snapshot.")
