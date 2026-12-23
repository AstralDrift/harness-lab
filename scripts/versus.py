#!/usr/bin/env python3
"""Write the ab.py experiment for awl against other harnesses on one task list, one attempt each, the lead changing by task.

  scripts/versus.py NAME BINARY COMMIT --first-job N [--env AWL_CTX=128000 ...] [--against pi oppi ...] [--window pi=128000 ...] [--awl-repo DIR]

BINARY is a clean build of COMMIT; its --version must say so. Its source file is written beside it (README.md, "Paired
experiments"). The experiment goes to scorecard/filled/NAME.json, and nothing that exists is overwritten or run.
`ab.py run` on it does the trials, `ab.py report` the comparison.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import ab
from score import read_list

ROOT = Path(__file__).resolve().parents[1]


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
        exp = dict(name=o.name, model="muse-glimmer-1.5", effort="xhigh", first_job=o.first_job, tasks=read_list(o.tasks),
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
        print(f"{file}\n{said}; {len(exp['tasks'])} tasks, {len(exp['arms'])} arms, jobs {o.first_job} to {last}")
        return 0
    except (ab.Refused, OSError) as e:
        print(f"versus: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
