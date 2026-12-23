#!/usr/bin/env python3
"""Write the ab.py experiment for awl against other harnesses on one task list, with the rules that decide it.

  scripts/versus.py NAME BINARY COMMIT --first-job N [--env AWL_CTX=128000 ...] [--against pi oppi ...] [--window pi=128000 ...]
                     [--rounds 3] [--model NAME --effort LEVEL] [--tasks FILE] [--awl-repo DIR] [--lab DIR]

BINARY is a clean build of COMMIT; its --version must say so. Its source file is written beside it (README.md, "Paired
experiments"). The experiment goes to scorecard/filled/NAME.json, and nothing that exists is overwritten or run.
Every round takes each task once per harness, one after the other. The lead changes from task to task, and on each task from
round to round. `ab.py run --round N` does a round, `ab.py report` compares, scripts/records.py checks the records.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import ab
from score import read_list

ROOT = Path(__file__).resolve().parents[1]


def rules(tasks, rounds, others):
    """Fixed before the first trial, and applied by ab.verdict(). A change here is another experiment."""
    n = len(tasks) * rounds
    return dict(rounds=rounds, text=[
        f"Tasks: the {len(tasks)} in this file, all of them, {rounds} round{'s' * (rounds > 1)}. That is {n} pairs for awl against each of: {', '.join(others)}. No task is added, dropped or repeated afterwards.",
        "The builds, versions and settings of every harness stay as they are here until the last round has ended.",
        "Main measure: solves, by the task's own grader. A timeout counts as the grader finds it.",
        "A harness wins on solves only if both hold after the last round: the 95% interval of the difference, drawn over whole tasks, leaves out zero, "
        "and the two-sided sign test over the pairs that only one of them solved gives p < 0.05. Otherwise it is too close to call.",
        "Second measure: cost in token units at 0.15 to 0.03 to 0.5 for uncached input, cached input and output, over all tasks and over the pairs both solved. "
        "One is cheaper only if the 95% interval of the ratio, drawn over whole tasks, leaves out 1. The overall scores at 70/30 and 50/50 are reported and decide nothing.",
        "The attempts at one task are not independent, so every interval that decides draws whole tasks.",
        "Stop: after the last round, whatever the earlier rounds show. A round may be read when it is over, but it changes nothing in this comparison. "
        "Only a fault of the setup stops it earlier (three gaps in a row), and then it goes on where it stopped.",
        f"A trial without a verdict because of the setup is left out with its pair and not run again. With fewer than {ab.COVERED:.0%} of the pairs there is no verdict.",
        "What 60 pairs on 20 tasks can show, by simulation with the mix of easy and hard tasks that public results have: a true lead of 5 points is found about 1 time in 10, "
        "10 points 3 in 10, 15 points 2 in 3, 20 points 9 in 10. So too close to call does not mean equal."])


def settings(pairs):
    out = dict(x.partition("=")[::2] for x in pairs)
    if len(out) != len(pairs) or not all(k and v for k, v in out.items()):
        raise ab.Refused("settings are NAME=VALUE, each name once")
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("name")
    p.add_argument("binary", type=Path)
    p.add_argument("commit")
    p.add_argument("--first-job", type=int, required=True)
    p.add_argument("--env", nargs="+", default=[], help="awl's settings, AWL_NAME=VALUE")
    p.add_argument("--against", nargs="+", default=["pi"], choices=ab.AGENTS)
    p.add_argument("--window", nargs="+", default=[], help="HARNESS=TOKENS: the window it is told, by default the served one")
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--model", default="muse-glimmer-1.5", help="the served name")
    p.add_argument("--effort", default="xhigh", help="the reasoning effort the proxy sets")
    p.add_argument("--awl-repo", type=Path, default=Path.home() / "Dev/awl", help="repository that holds COMMIT")
    p.add_argument("--tasks", type=Path, default=ROOT / "tasks/wide20.txt")
    p.add_argument("--lab", type=Path, default=ROOT, help="harness-lab checkout with jobs/ and cache/")
    o = p.parse_intermixed_args(argv)
    try:
        run = lambda *args: subprocess.run(args, capture_output=True, text=True).stdout.strip()
        binary = o.binary.expanduser().resolve(strict=True)
        commit = run("git", "-C", str(o.awl_repo.expanduser()), "rev-parse", "--verify", o.commit + "^{commit}")
        said = run(str(binary), "--version")
        if not commit or f"({commit[:7]})" not in said:
            raise ab.Refused(f"the binary says {said!r}, which is not commit {o.commit}")
        windows = settings(o.window)
        if extra := set(windows) - set(o.against):
            raise ab.Refused(f"--window for {', '.join(sorted(extra))}, which does not take part")
        awl = dict(label="awl", binary=str(binary), sha256=ab.sha256(binary), env=settings(o.env))
        tasks = read_list(o.tasks)
        exp = dict(name=o.name, model=o.model, effort=o.effort, first_job=o.first_job, rules=rules(tasks, o.rounds, o.against), tasks=tasks * o.rounds,
                   arms=[awl, *(dict(label=a, agent=a, env={"WINDOW": windows[a]} if a in windows else {}) for a in o.against)])
        file = o.lab.resolve() / "scorecard/filled" / f"{o.name}.json"
        file.parent.mkdir(parents=True, exist_ok=True)
        patch = ab.source(awl)
        if not patch.exists():
            patch.write_text(f"commit {commit}\n")
        with open(file, "x") as f:
            json.dump(exp, f, indent=1)
            f.write("\n")
        try:
            ab.load(file, o.lab.resolve())
        except ab.Refused:
            file.unlink()
            raise
        last = o.first_job + len(exp["tasks"]) * len(exp["arms"]) - 1
        print(f"{file}\n{said}; {len(tasks)} tasks, {o.rounds} rounds, {len(exp['arms'])} arms, jobs {o.first_job} to {last}")
        return 0
    except (ab.Refused, OSError) as e:
        print(f"versus: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
