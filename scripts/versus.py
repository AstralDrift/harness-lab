#!/usr/bin/env python3
"""Write the ab.py experiment for awl against other harnesses on one task list, with the rules that decide it.

  scripts/versus.py NAME BINARY COMMIT --first-job N [--env AWL_CTX=128000 ...] [--against pi oppi ...] [--window pi=128000 ...]
  scripts/versus.py NAME [BINARY COMMIT] --first-job N --setup local-llm --harness awl|pi|awl pi --set tb|swe|full|sample|wide20
                     with the public local model board's setup; --tasks LIST in place of --set is for finding causes and gives no score
                     [--rounds 3] [--tasks FILE] [--awl-repo DIR] [--lab DIR]

BINARY is a clean build of COMMIT; its --version must say so. Its source file is written beside it (README.md, "Paired
experiments"). The experiment goes to scorecard/filled/NAME.json, and nothing that exists is overwritten or run.
Every round takes each task once per harness, one after the other. The lead changes from task to task, and on each task from
round to round. `ab.py run --round N` does a round, `ab.py report` compares, scripts/records.py checks the records.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import ab
import board_setup
from score import read_list

ROOT = Path(__file__).resolve().parents[1]


SECOND = ("Second try: Harbor repeats nothing. An attempt is spoiled when the last request before the agent ended got no answer from the model server (status 5xx, 408, 429 or none, or a reply "
          "broken off), when no request was sent, when the container or the agent did not start, or when the grader gave no verdict. The proxy's and the relay's records decide this, for every harness "
          "by the same rule, before anybody looks at the verdict or the exit code. A spoiled attempt is run once more, and the last one counts. Its records are kept, and its calls and cost are reported apart. "
          "A failed call that the harness got over spoils nothing, and neither does a request that was refused as wrong.")
LOAD = f"Load: the machine's load and free memory are recorded for every trial. Busy means {ab.BUSY}. Trials on a busy machine are named in the report and stay in it."
SHIPPED = ("RETRIES", "TIMEOUT", "MAX_STEPS", "DEADLINE", "CTX_MODE", "RESET_AT", "ELIDE", "THINK_MAX", "THINK_BUDGET", "THINKING", "REPEAT", "KEEP_REASONING", "PLAN", "CHANGES", "AGENTS",
           "PROFILE", "SYSTEM", "VISION", "REDACT", "ADVISOR")
PI_SETTINGS = ("Pi 1.10.0: contextWindow 262144 and maxTokens 32768 in models.json, reasoning true but no effort sent, no developer role and no store; --print, --mode json; no version check or telemetry. "
               "Up to 3 nudges when a run ends on an empty reply, as on the public board. Shipped defaults: compaction on, reserveTokens 16384 (it starts at 245760), keepRecentTokens 20000; 3 retries from 2 s on.")


def awl_settings(repo, commit, env):
    """What awl runs with under the public setup: what we set, then the defaults its own documentation gives at that commit."""
    said = subprocess.run(["git", "-C", str(repo), "show", f"{commit}:docs/settings.md"], capture_output=True, text=True).stdout
    shipped = {k: v.replace("`", "") for k, v in re.findall(r"^\| `AWL_(\w+)` \| ([^|]*?) \|", said, re.M)}
    ours = {"AWL_REASONING": "off (no effort sent)", "AWL_MAX_TOKENS": board_setup.REPLY, "AWL_SANDBOX": "off (the task's container is the sandbox)", **env}
    return ("awl: " + ", ".join(f"{k}={v}" for k, v in ours.items()) + f"; window {board_setup.WINDOW} from /v1/models. Shipped defaults: "
            + (", ".join(f"AWL_{k} {shipped[k]}" for k in SHIPPED if k in shipped and "AWL_" + k not in env) or "as in its docs/settings.md") + ".")


def earlier(lab):
    """How many trials of awl each task has had in this checkout's jobs/."""
    n = {}
    for file in (lab / "jobs").glob("*/*__*/result.json"):
        try:
            d = json.loads(file.read_text())
            if d["agent_info"]["name"] == "awl":
                n[d["task_name"].split("/")[-1]] = n.get(d["task_name"].split("/")[-1], 0) + 1
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return n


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
        "One is cheaper only if the 95% interval of the ratio, drawn over whole tasks, leaves out 1 and a test that swaps the two at random, task by task, gives p < 0.05. The overall scores at 70/30 and 50/50 are reported and decide nothing.",
        "The attempts at one task are not independent, so every interval that decides draws whole tasks.",
        "Stop: after the last round, whatever the earlier rounds show. A round may be read when it is over, but it changes nothing in this comparison. "
        "Only a fault of the setup stops it earlier (three gaps in a row), and then it goes on where it stopped.",
        SECOND, f"If that attempt is spoiled too, the task is left out with its pair. With fewer than {ab.COVERED:.0%} of the pairs there is no verdict.",
        "What 60 pairs on 20 tasks can show, by simulation with the mix of easy and hard tasks that public results have: a true lead of 5 points is found about 1 time in 10, "
        "10 points 3 in 10, 15 points 2 in 3, 20 points 9 in 10. So too close to call does not mean equal."])


def board_rules(tasks, rounds, harnesses, purpose=None, known=None, settings=()):
    """The same under the public board's setup, where a task mostly comes once. scripts/index.py gives the scores."""
    out = [f"Setup: the public local model board's ({board_setup.NAME}, scripts/board_setup.py): {board_setup.WINDOW} tokens of context, replies of up to {board_setup.REPLY}, "
           "no effort or sampling named in any request, 2.5 times each task's time limits.",
           f"Order: shuffled once with the seed {board_setup.SEED}, the tasks awl was developed with dealt evenly over {board_setup.PARTS} equal stretches.",
           "Settings: both are told the same window, and each otherwise keeps its shipped defaults.", *settings]
    known, used = known or {}, [t for t in tasks if (known or {}).get(t)]
    out.append(f"Earlier use: awl was run {sum(known.get(t, 0) for t in used)} times before on {len(used)} of these {len(tasks)} tasks, {sum(known.get(t, 0) for t in tasks if t in board_setup.worked_on())} of them on the "
               f"{sum(t in board_setup.worked_on() for t in tasks)} it was developed with. The report names each count, and gives a full run's score without those tasks as well.")
    if purpose:
        out.insert(0, ab.PURPOSES[purpose])
    if len(harnesses) > 1 and not purpose:
        text = rules(tasks, rounds, harnesses[1:])["text"]
        n = len(tasks) * rounds
        return dict(rounds=rounds, text=[*out, *text[:7],
            SECOND, "If that attempt is spoiled too, the task is left out with its pair. "
            f"With fewer than {ab.COVERED:.0%} of the pairs there is no verdict.",
            f"What {n} pairs on {len(tasks)} tasks can show, by simulation with the mix of easy and hard tasks that public results have: a true lead of 5 points is found "
            "about 1 time in 10, 10 points 1 in 3, 15 points 7 in 10, 20 points 9 in 10. So too close to call does not mean equal." if rounds == 1 and len(tasks) >= 88 else
            f"{n} pairs on {len(tasks)} tasks: too close to call does not mean equal.", LOAD])
    return dict(rounds=rounds, text=out + [
        f"Tasks: the {len(tasks)} in this file, all of them, {rounds} attempt{'s' * (rounds > 1)} each. Builds and settings stay as they are here until the end.",
        SECOND, "If that attempt is spoiled too, the task counts as not solved in a score.", LOAD,
        "Stop: after the last task, whatever the results so far. Only a fault of the setup stops it earlier (three gaps in a row), and then it goes on where it stopped."])


def settings(pairs):
    out = dict(x.partition("=")[::2] for x in pairs)
    if len(out) != len(pairs) or not all(k and v for k, v in out.items()):
        raise ab.Refused("settings are NAME=VALUE, each name once")
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("name")
    p.add_argument("binary", type=Path, nargs="?")
    p.add_argument("commit", nargs="?")
    p.add_argument("--first-job", type=int, required=True)
    p.add_argument("--env", nargs="+", default=[], help="awl's settings, AWL_NAME=VALUE")
    p.add_argument("--against", nargs="+", default=None, choices=[a for a in ab.AGENTS if a != "pi-board"], help="default: pi")
    p.add_argument("--harness", nargs="+", choices=("awl", "pi"), help="with --setup: who runs (default: awl)")
    p.add_argument("--setup", choices=[board_setup.NAME])
    p.add_argument("--set", choices=("tb", "swe", "full", "sample", "wide20"), help="the tasks, with --setup")
    p.add_argument("--window", nargs="+", default=[], help="HARNESS=TOKENS: the window it is told, by default the served one")
    p.add_argument("--rounds", type=int, help="default: 3, or 1 with --setup")
    p.add_argument("--awl-repo", type=Path, default=Path.home() / "Dev/awl", help="repository that holds COMMIT")
    p.add_argument("--tasks", type=Path, help="default: tasks/wide20.txt")
    p.add_argument("--lab", type=Path, default=ROOT, help="harness-lab checkout with jobs/ and cache/")
    o = p.parse_intermixed_args(argv)
    if o.setup and (o.against or o.window or bool(o.set) == bool(o.tasks)):
        p.error("--setup takes --set or --tasks, --harness in place of --against, and sets the window itself")
    if not o.setup and (o.set or o.harness):
        p.error("--set and --harness go with --setup")
    who = sorted(set(o.harness or ["awl"])) if o.setup else ["awl", *(o.against or ["pi"])]
    if ("awl" in who) != bool(o.commit) or o.env and "awl" not in who:
        p.error("BINARY, COMMIT and --env are for awl, and awl needs the first two")
    o.against, o.rounds = [x for x in who if x != "awl"], o.rounds or (1 if o.setup else 3)
    try:
        run = lambda *args: subprocess.run(args, capture_output=True, text=True).stdout.strip()
        awl = []
        if "awl" in who:
            binary = o.binary.expanduser().resolve(strict=True)
            commit = run("git", "-C", str(o.awl_repo.expanduser()), "rev-parse", "--verify", o.commit + "^{commit}")
            said = run(str(binary), "--version")
            if not commit or f"({commit[:7]})" not in said:
                raise ab.Refused(f"the binary says {said!r}, which is not commit {o.commit}")
            awl = [dict(label="awl", binary=str(binary), sha256=ab.sha256(binary), env=settings(o.env))]
        windows = settings(o.window)
        if extra := set(windows) - set(o.against):
            raise ab.Refused(f"--window for {', '.join(sorted(extra))}, which does not take part")
        tasks = board_setup.tasks(o.lab.resolve(), o.set) if o.set else read_list(o.tasks or ROOT / "tasks/wide20.txt")
        tasks = board_setup.ordered(tasks) if o.setup else tasks
        known = earlier(o.lab.resolve())
        how = dict(rules=rules(tasks, o.rounds, o.against))
        if o.setup:
            purpose = "causes" if o.tasks else "shakedown" if o.set in board_setup.LISTS else None
            told = [awl_settings(o.awl_repo.expanduser(), commit, awl[0]["env"])] if awl else []
            how = dict(setup=o.setup, rules=board_rules(tasks, o.rounds, who, purpose, known, [*told, *([PI_SETTINGS] if o.against else [])]), **(dict(purpose=purpose) if purpose else {}))
        exp = dict(name=o.name, model="muse-glimmer-1.5", effort=board_setup.EFFORT if o.setup else "xhigh", first_job=o.first_job,
                   earlier={t: known[t] for t in tasks if t in known}, **how, tasks=tasks * o.rounds,
                   arms=[*awl, *(dict(label=a, agent="pi-board" if o.setup else a, env={"WINDOW": windows[a]} if a in windows else {}) for a in o.against)])
        file = o.lab.resolve() / "scorecard/filled" / f"{o.name}.json"
        file.parent.mkdir(parents=True, exist_ok=True)
        if awl and not (patch := ab.source(awl[0])).exists():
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
        print(f"{file}\n{said if awl else 'without awl'}; {len(tasks)} tasks, {o.rounds} rounds, {len(exp['arms'])} arms, jobs {o.first_job} to {last}")
        return 0
    except (ab.Refused, OSError, ValueError) as e:
        print(f"versus: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
