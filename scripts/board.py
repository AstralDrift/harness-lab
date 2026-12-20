"""Compare fixed local task lists with public trial verdicts, with no model requests."""
import argparse
import csv
import gzip
import hashlib
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

from score import load_job, read_list

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "cache/board-v0.1.20/trials.csv.gz"
SHA256 = "c63b5d2e2ecf0be40b512981e3a3448843b146291535c667c966b4bca6ff7ba6"
CELLS = {("Qwen/Qwen4-35B-A3B-FP8", "high"): "Qwen4 high",
         ("thinkingmachines/Inkling-2-Mini", "max"): "Inkling 2 max"}


def select(rows, tasks):
    cells = defaultdict(lambda: defaultdict(dict))
    for r in rows:
        name = CELLS.get((r["model"], r["effort"]))
        if not name or r["benchmark"] != "terminal-bench-2.1" or r["task"] not in tasks:
            continue
        if r["verdict"] == "infra-excluded":
            continue
        task = cells[name, r["harness"]][r["task"]]
        attempt = r["attempt"]
        if attempt not in ("1", "2", "3") or attempt in task or r["verdict"] not in ("pass", "fail"):
            raise ValueError("unexpected or duplicate attempt")
        task[attempt] = int(r["verdict"] == "pass")
    scores = defaultdict(dict)
    for (model, harness), records in cells.items():
        if set(tasks) == records.keys() and all(len(r) == 3 for r in records.values()):
            scores[model][harness] = mean(mean(r.values()) for r in records.values())
    return scores


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage", choices=["wide10", "wide20", "focus4"])
    p.add_argument("--tag", help="local awl job suffix, requires complete coverage")
    args = p.parse_args()
    if not FILE.exists() or hashlib.sha256(FILE.read_bytes()).hexdigest() != SHA256:
        p.error("missing or changed public snapshot, see README")
    tasks = read_list(ROOT / "tasks" / (args.stage + ".txt"))
    with gzip.open(FILE, "rt", newline="") as fp:
        scores = select(csv.DictReader(fp), tasks)
    print(f"v0.1.20 | Terminal-Bench 2.1 | {args.stage} | {len(tasks)} tasks")
    for model in CELLS.values():
        group = scores[model]
        if len(group) != 25:
            p.error(f"{model} has {len(group)} complete harnesses, expected 25")
        best = max(group.values())
        leaders = ", ".join(sorted(h for h, v in group.items() if v == best))
        print(f"{model}: median {median(group.values()):.1%}, Oppi {group['oppi']:.1%}, "
              f"goose {group['goose']:.1%}, highest observed {best:.1%} ({leaders})")
    if args.tag:
        job = load_job(ROOT / "jobs" / f"{args.stage}-glimmer-awl-{args.tag}", proxy_dir=ROOT / "jobs/proxy")
        if (set(job.attempts) != set(tasks) or job.unscored
                or any(len(a) != 1 for a in job.attempts.values())):
            p.error("need exactly one clean awl attempt per task")
        print(f"Local Glimmer awl: {job.mean(tasks):.1%} (one attempt per task)")
    print("Public cells use three scored attempts per task. Cross-model comparisons are descriptive only.")


if __name__ == "__main__":
    main()
