"""Read-only task matrix and paired counts for a serial benchmark batch."""
import argparse
import json
from pathlib import Path

from score import load_job, read_list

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
    args = parser.parse_args()
    try:
        report(args.stage, args.tag)
    except json.JSONDecodeError:
        raise SystemExit("Result or proxy log is being written. Refresh the snapshot.")
