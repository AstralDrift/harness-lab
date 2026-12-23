#!/usr/bin/env python3
"""Read-only progress snapshot for the wide benchmark runner."""
import json
import subprocess
import sys
import time
from pathlib import Path

from score import load_job, read_list

root = Path(__file__).resolve().parents[1]
tag = sys.argv[1] if len(sys.argv) > 1 else "w1"
stage = sys.argv[2] if len(sys.argv) > 2 else "wide10"
if stage not in ("wide10", "wide20", "deepswe-sample"):
    sys.exit("expected wide10, wide20 or deepswe-sample")
out = root / "scorecard/filled" / f"{stage}-{tag}"
tasks = read_list(out / "tasks.txt")
agents = (out / "agents.txt").read_text().split() if (out / "agents.txt").exists() else ["pi", "oppi", "goose", "awl"]
status = (out / "status").read_text().splitlines()
unit = (out / "unit").read_text().strip() if (out / "unit").exists() else f"hlab-{stage}-{tag}"
state = subprocess.run(["systemctl", "--user", "is-active", "--", unit],
                       capture_output=True, text=True).stdout.strip()
rows = []
done = 0
active = ""
for agent in agents:
    path = root / "jobs" / f"{stage}-glimmer-{agent}-{tag}"
    try:
        job = load_job(path, proxy_dir=path.parent / "proxy")
    except (json.JSONDecodeError, FileNotFoundError):
        print("Harbor is writing results. Refreshing…")
        sys.exit()
    scores = job.task_scores()
    gaps = set(job.gaps())
    done += len(scores) + len(gaps)
    calls = job.proxy_rows or []
    tokens = job.tokens()["completion"]
    rows.append(f"{agent:<8} {len(scores)+len(gaps):>2}/{len(tasks)} {sum(scores.values()):>5.0f}"
                f" {len(scores)-sum(scores.values()):>5.0f} {len(gaps):>5} {len(calls):>7}"
                f" {tokens:>11,} {job.model_s() or 0:>8.0f}")
    if status and status[-1].endswith("starting " + agent) and state == "active":
        pending = [p for p in path.glob("*__*") if p.is_dir() and not (p / "result.json").exists()]
        task = pending[-1].name.split("__")[0] if pending else "between trials"
        active = f"Running   {agent}  /  {task}"
        if calls:
            last = calls[-1]
            age = max(0, int(time.time() - last["t0"] - last["model_s"]))
            active += f"   |   Last reply {age}s ago (HTTP {last['status']})"
total = len(agents) * len(tasks)
print(f"HARNESS LAB    Glimmer Q4    {tag}    {state or 'unknown'}    {time.strftime('%H:%M:%S')}")
if (out / "cpu-note.txt").exists():
    print((out / "cpu-note.txt").read_text().strip())
print(f"\n[{'#'*done}{'.'*(total-done)}]  {done}/{total} finished\n")
print("Harness   Done  Pass  Fail  Gaps   Calls  Output tok  Model s")
print(*rows, sep="\n")
print("\n" + (active or (status[-1] if status else "Preparing")))
print("Provisional results. Gaps include setup failures and retries.")
