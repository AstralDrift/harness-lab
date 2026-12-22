"""Summarize independent, same-build, fully metered attempts on the same tasks."""
import argparse
import json
from itertools import combinations
from pathlib import Path
from statistics import mean

from awl_qa import ROOT, audit


def summarize(runs):
    if len(runs) < 2 or not runs[0] or any(r.keys() != runs[0].keys() for r in runs):
        raise ValueError("need at least two runs with identical nonempty task sets")
    changed = [t for t in runs[0] if len({r[t].get("system_bytes") for r in runs}) > 1]
    if changed:
        raise ValueError(f"system prompt size differs under one commit, not repeats: {', '.join(changed)}")
    outcomes = {t: [int(r[t]["passed"]) for r in runs] for t in sorted(runs[0])}
    flips = {t: mean(a != b for a, b in combinations(v, 2)) for t, v in outcomes.items()}
    return outcomes, flips


def report(runs):
    outcomes, flips = summarize(runs)
    print("Task                          Results    Pair disagreement   Calls   Output tok   Model s")
    for t, values in outcomes.items():
        calls, tokens, seconds = [mean(r[t][k] for r in runs) for k in ("calls", "output", "seconds")]
        print(f"{t:29} {''.join(map(str, values)):10} {flips[t]:17.1%} {calls:7.1f} {tokens:12,.0f} {seconds:9.1f}")
    values = list(outcomes.values())
    print(f"Mean pass {mean(map(mean, values)):.1%} | All attempts {mean(map(all, values)):.1%} | "
          f"Any attempt {mean(map(any, values)):.1%} | Pair disagreement {mean(flips.values()):.1%}")
    print("Costs are per attempt. Disagreement is the share of unlike pairs within a task, averaged over tasks.")
    print("Repeated tuning data cannot establish generalization or identify a cause of variation.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("sha")
    p.add_argument("jobs", nargs="+")
    args = p.parse_args()
    if len(set(args.jobs)) != len(args.jobs) or any(Path(j).name != j for j in args.jobs):
        p.error("supply distinct job names without directory components")
    stage = args.jobs[0].split("-")[0]
    if stage not in ("focus4", "wide10", "wide20", "confirm", "heldout") or not all(j.startswith(stage+"-glimmer-awl-") for j in args.jobs):
        p.error("use one awl stage")
    policies = set()
    for job in args.jobs:
        env = json.loads((ROOT / "jobs" / job / "config.json").read_text())["environment"]
        policies.add((env.get("cpu_enforcement_policy", "auto"), env.get("override_cpus")))
    if len(policies) != 1:
        p.error("mixed CPU policies, compare like with like")
    print("CPU enforcement, override:", policies.pop())
    report([audit(j, stage, args.sha) for j in args.jobs])
