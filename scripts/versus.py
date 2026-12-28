#!/usr/bin/env python3
"""Write the ab.py experiment for awl against other harnesses on one task list, with the rules that decide it.

  scripts/versus.py NAME BINARY COMMIT --first-job N [--env AWL_CTX=128000 ...] [--against pi oppi ...] [--window pi=128000 ...]
  scripts/versus.py NAME [BINARY COMMIT] --first-job N --setup local-llm --harness awl|pi|awl pi --set tb|swe|full|sample|wide20|check
                     with the public local model board's setup; --tasks LIST in place of --set is for finding causes and gives no score
                     (scripts/local-llm.sh does this and the run in one command). check: the tasks that scripts/release_check.py drew for COMMIT, awl alone
                     [--rounds 3] [--tasks FILE] [--awl-repo DIR] [--lab DIR]

BINARY is a clean build of COMMIT; its --version must say so. Its source file is written beside it (README.md, "Paired
experiments"). The experiment goes to scorecard/filled/NAME.json, and nothing that exists is overwritten or run.
Every round takes each task once per harness, one after the other. The lead changes from task to task, and on each task from
round to round. `ab.py run --round N` does a round, `ab.py report` compares, scripts/records.py checks the records.
"""
import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import ab
import board_setup
import index
import release_check
import server
import web_filter
from score import read_list

ROOT = Path(__file__).resolve().parents[1]


DOWNLOAD = ("On Terminal-Bench a task not solved is spoiled too when the grader's output names a failed download and its test report is missing, since then no test ran. "
            "These two rules alone look at the verdict. ")
SECOND = ("Second try: Harbor repeats nothing. An attempt is spoiled when the last request before the agent ended got no answer from the model server (status 5xx, 408, 429 or none, or a reply "
          "broken off), when the relay that keeps the records was gone at the end, when no request was sent, when the container or the agent did not start, or when the grader gave no verdict, also after a timeout. The proxy's and the relay's records decide this, for every harness "
          "by the same rule, before anybody looks at the verdict or the exit code. A spoiled attempt is run once more, and the last one counts. Its records are kept, and its calls and cost are reported apart. "
          "A failed call that the harness got over spoils nothing, and neither does a request that was refused as wrong. "
          "Before every attempt the model server itself is asked for one token. While it does not answer, or another Harbor run is on the machine, no attempt starts, and the run waits. "
          f"No attempt starts with less than {ab.ROOM} GB free on the disks of the records and of Docker. A task not solved while less than {ab.FULL} GB were free there is spoiled too, for every harness; "
          "a task solved in spite of it stays solved. " + DOWNLOAD +
          "An attempt during which the runner itself was stopped uses up no try of either harness: it is run again, kept, and named in the report. "
          "Two kinds of gap are the harness's own and get no second try: a request that named an effort other than the experiment's, and a pass that left no trajectory to check.")
STOP = ("Stop: after the last task, whatever the results so far. A fault of the setup (three gaps in a row, a full disk, a lost proxy), the file jobs/stop-NAME or a number of tasks "
        "given beforehand (STOP_AFTER) ends it earlier, and then it goes on where it stopped.")
LOAD = f"Load: the machine's load and free memory are recorded for every trial. Busy means {ab.BUSY}. Trials on a busy machine are named in the report and stay in it."
PI_SETTINGS = ("Pi 1.10.0: contextWindow 262144 and maxTokens 32768 in models.json, reasoning true but no effort sent, text input only, no developer role and no store; --print, --mode json; "
               "PI_OFFLINE=1, PI_SKIP_VERSION_CHECK=1, PI_TELEMETRY=0. One thing is neither shipped nor given to awl: up to 3 nudges when a run ends on an empty reply, as the public board gives Pi. "
               "Shipped defaults: compaction on, reserveTokens 16384 (it starts at 245760), keepRecentTokens 20000; 3 retries from 2 s on. Everything else is as Pi ships it.")


def awl_settings(repo, commit):
    """What awl runs with under the public setup: what we set, then every default its own documentation gives at that commit."""
    said = subprocess.run(["git", "-C", str(repo), "show", f"{commit}:docs/settings.md"], capture_output=True, text=True).stdout
    shipped = {k: v.replace("`", "") for k, v in re.findall(r"^\| `AWL_(\w+)` \| ([^|]*?) \|", said, re.M)}
    if not shipped:
        raise ab.Refused(f"docs/settings.md of awl at {commit[:12]} has no table of AWL_ settings and defaults, so the rules could not list awl's settings")
    ours = {"AWL_REASONING": "off (no effort sent)", "AWL_MAX_TOKENS": board_setup.REPLY, "AWL_SANDBOX": "off (the task's container is the sandbox)"}
    rest = sorted(set(re.findall(r"\bAWL_[A-Z][A-Z_]*[A-Z]\b", said)) - set(ours) - {"AWL_" + k for k in shipped})
    return ("awl: " + ", ".join(f"{k}={v}" for k, v in ours.items()) + f"; window {board_setup.WINDOW} from /v1/models. Shipped defaults, from its docs/settings.md: "
            + ", ".join(f"AWL_{k} {v or '(empty)'}" for k, v in shipped.items() if "AWL_" + k not in ours) + "."
            + (f" Named there without a default in a table, and not set: {', '.join(rest)}." if rest else ""))


def earlier(lab):
    """How many trials of awl each task has had, by the results saved in this checkout's jobs/."""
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


def swe_rules(tasks, scored):
    """What holds for the DeepSWE tasks among these."""
    swe = [t for t in tasks if board_setup.is_swe(t)]
    if not swe:
        return []
    touched = sum(t in index.LOCALHOST for t in swe)
    return [f"DeepSWE: v1.0, commit {board_setup.SWE_TAG} of {board_setup.SWE_URL}, with the board's changes to it ({board_setup.SWE_PIN[:7]}, made by scripts/board_setup.py): the agent is offline but for the model, "
            f"the grader is online, and the grading of three tasks is repaired whose own reference solution fails without that: {', '.join(board_setup.FIXES)}. "
            "The grader looks at the files as the agent leaves them, so nothing has to be committed.",
            "Localhost: here an agent can reach a server that it starts in its container. The board's Pi could not, since the board blocks TCP to localhost while the agent works. "
            f"{touched} of these {len(swe)} tasks may be touched by that (tasks/deepswe-localhost.txt)" + (", and scores.md gives the score without them too." if scored else ".")]


def limits(tasks):
    """The time each dataset among these gets, as words."""
    kinds = [k for k in board_setup.DATASETS if k in set(map(board_setup.kind, tasks))]
    say = lambda k: "each task's own time limits, not stretched" if board_setup.DATASETS[k].time == "1" else f"{board_setup.DATASETS[k].time} times each task's time limits"
    return say(kinds[0]) if len({board_setup.DATASETS[k].time for k in kinds}) == 1 else ", ".join(f"on {board_setup.DATASETS[k].title} {say(k)}" for k in kinds)


def new_rules(tasks):
    """What holds for the tasks among these that are from the datasets of a release check."""
    kinds, out = set(map(board_setup.kind, tasks)), []
    if "tb4" in kinds:
        out.append(f"Terminal-Bench 4.1: the prebuilt release v4.1.0 ({board_setup.DATASETS['tb4'].pin[:7]}, made by scripts/board_setup.py), with the network as each task ships it. "
                   "The grader runs in a container of its own, which gets the same CPUs and memory and sees only the files that the task hands over. A task keeps its git history as it ships. "
                   "The agent is online, and solutions of these tasks are published: nothing keeps it from them. scores.md names every task on which it asked for a page of the benchmark. "
                   "A verdict stands whatever the grader printed.")
    if "ml" in kinds:
        out.append(f"SWE-bench Multilingual: version 1.0 of Harbor's registry, commit {board_setup.ML_COMMIT[:7]} of {board_setup.ML_URL} ({board_setup.DATASETS['ml'].pin[:7]}, made by scripts/board_setup.py). "
                   "The agent is offline but for the model, and the grader is online. Every remote, branch and tag later than the task's base commit is removed from the repository before the agent starts, "
                   "and the later commits themselves where git gc works. The grader's own Python is held at 3.13, since on 3.15 it can crash before it grades. "
                   "A 0 is no verdict only when the end of the grader's log shows that the grading program never began: uv was missing, a download of uv's failed, or an import did. "
                   "Any other crash, one while it reads the tests' output for example, counts as not solved.")
    if kinds & {"tb4", "ml"}:
        out.append("On the datasets of a release check a grader that ran out of time or left no reward counts as not solved, since the agent's code can cause that.")
    return out


def check_rules(tasks, draw, known, settings, engine=None):
    """The rules of a release check. Nothing is compared, so there is nothing about Pi or the board's scores."""
    shown = [t for t in tasks if release_check.PASSES in release_check.outcomes(draw, t)]
    parts = [f"{len(g['tasks'])} of {g['part']}{' in ' + g['group'] if g['group'] else ''}" for g in draw["groups"]]
    return dict(rounds=1, text=[
        ab.PURPOSES["check"],
        f"Draw: every eligible task (tasks/release-*.txt) sorted by the SHA-256 of COMMIT/PART/TASK with the release's commit {draw['commit']}, and the first taken: {', '.join(parts)} (scripts/release_check.py).",
        "Replaced before the model ran, because the reference solution did not pass here: " + ("; ".join(f"{x['task']} by {x['by']} ({x['reason']})" for x in draw["replaced"]) or "none") + ".",
        f"Reference solutions: when this was written, those of {len(shown)} of the {len(tasks)} tasks had been seen to pass here" + (f". Not of {', '.join(t for t in tasks if t not in shown)}." if len(shown) < len(tasks) else "."),
        "What every run of a reference solution came to: " + "; ".join(release_check.solution_said(draw, t) for t in [*(x["task"] for x in draw["replaced"]), *tasks]) + ".",
        f"Setup: {board_setup.NAME} (scripts/board_setup.py): {board_setup.WINDOW} tokens of context, replies of up to {board_setup.REPLY}, no effort or sampling named in any request. Time: {limits(tasks)}.",
        server.rule(engine, compare=False), *new_rules(tasks),
        f"Order: shuffled once with the seed {board_setup.SEED}. awl was developed with none of these tasks.",
        "Settings: awl keeps its shipped defaults, but for what is named here.", *settings,
        "Time limit: awl and everything it started in the container is stopped before the grader runs.",
        f"Earlier use, by the trials saved in this lab: awl was run {sum(known.get(t, 0) for t in tasks)} times before on {sum(bool(known.get(t)) for t in tasks)} of these {len(tasks)} tasks.",
        f"Tasks: the {len(tasks)} in this file, all of them, one attempt each. The build and its settings stay as they are here until the end.",
        SECOND.replace(DOWNLOAD, "On SWE-bench a task not solved is spoiled too when the grading program never began. These two rules alone look at the verdict. "),
        "If that attempt is spoiled too, the task has no verdict, and the page says so.", LOAD,
        "Result: for each dataset how many of its tasks were solved. No rate, no interval and no comparison, since these are too few tasks for any of them.",
        STOP])


def board_rules(tasks, rounds, harnesses, purpose=None, known=None, settings=(), engine=None, web=None):
    """The same under the public board's setup, where a task mostly comes once. scripts/index.py gives the scores.
    `engine`: the file with the model server's arguments. `web`: the web filter's list, where the run has one."""
    out = [f"Setup: the public local model board's ({board_setup.NAME}, scripts/board_setup.py): {board_setup.WINDOW} tokens of context, replies of up to {board_setup.REPLY}, "
           f"no effort or sampling named in any request, {limits(tasks)}.",
           server.rule(engine),
           *swe_rules(tasks, not purpose), *new_rules(tasks),
           *(["Localhost on Terminal-Bench: here an agent can reach a server that it starts in its container. The board's Pi could not" + (". " if web else ", and it reached the web only over HTTP and HTTPS through a filter. ") +
              "How many tasks that touches is not known."] if "tb" in map(board_setup.kind, tasks) else []),
           *([web_filter.rule(web)] if web else []),
           "Git history: on a DeepSWE task every remote, branch and tag later than the task's base commit is removed from /app/.git before the agent starts, and the later commits themselves where git gc works, "
           "for every harness, as the board's runner does it. "
           "A Terminal-Bench task keeps its /app/.git as it ships, for every harness, since the board's runner removes nothing there.",
           f"Order: shuffled once with the seed {board_setup.SEED}, the tasks awl was developed with dealt evenly over {board_setup.PARTS} equal stretches.",
           "Settings: each harness is told the same window and the same longest reply, and otherwise keeps its shipped defaults, but for what is named here.", *settings,
           "A reply that the model server cannot parse: the board continues Pi's session, up to 5 times, since December 23. Its repeat attempts from before had no such help, so Pi's published means may be a little low. Here nobody does that, and an attempt that ends on such a reply is spoiled and run once more."]
    if "awl" in harnesses:
        out.append("Time limit: awl and everything it started in the container is stopped before the grader runs, also a service it left running for the grader. "
                   "The board's runner stops only the process group of its agent's command. So on Terminal-Bench this can cost awl a task on which its time ran out."
                   + ((" Pi is not stopped: Harbor leaves it running, and the report counts its late calls." + (" With the web filter the model is out of its reach from then on." if web else "")) if "pi" in harnesses else ""))
    known, used = known or {}, [t for t in tasks if (known or {}).get(t)]
    out.append(f"Earlier use, by the trials saved in this lab: awl was run {sum(known.get(t, 0) for t in used)} times before on {len(used)} of these {len(tasks)} tasks, {sum(known.get(t, 0) for t in tasks if t in board_setup.worked_on())} of them on the "
               f"{sum(t in board_setup.worked_on() for t in tasks)} it was developed with. The report names each count, and a full run also gives the results on the tasks awl never saw, by themselves.")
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
        SECOND, "If that attempt is spoiled too, the task counts as not solved in the strict score. scores.md also gives a score counted the board's way. It leaves such a task out, unless the time had run out: that is a miss there at once, and here when the second attempt's time runs out without a verdict too. "
        "The board also grades an attempt that ends on a reply the server cannot parse, so that score may be a little too high.", LOAD,
        STOP])


def next_job(lab):
    """The first number after every job on disk, every claim and every experiment written so far."""
    used = [int(m[1]) for d in ("jobs", "jobs/proxy") for p in (lab / d).glob("awl-verify-*") if (m := re.match(r"awl-verify-(\d+)", p.name))]
    used += [int(p.name) for p in (lab / "jobs/claims").glob("*") if p.name.isdigit()]
    for file in (lab / "scorecard/filled").glob("*.json"):
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
            exp = json.loads(file.read_text())
            used.append(exp["first_job"] + len(exp["tasks"]) * len(exp["arms"]) - 1)
    return max(used, default=0) + 1


def goes_on(file, exp):
    """Whether this experiment was written before with the same tasks, harnesses and settings. Another one of the same name is refused."""
    if not file.exists():
        return False
    was = json.loads(file.read_text())
    if other := [k for k in ("setup", "purpose", "model", "effort", "tasks", "arms") if was.get(k) != exp.get(k)]:
        raise ab.Refused(f"{file.name} exists with other {', '.join(other)}; take another name")
    return True


def beside(lab, name, tasks):
    """Refuse a run for side-by-side pages before it starts when awl's run cannot give the other side."""
    exp, rows = ab.measured(lab / "scorecard/filled" / f"{name}.json", lab)
    if exp.get("setup") != board_setup.NAME or [a.get("agent", "awl") for a in exp["arms"]] != ["awl"]:
        raise ab.Refused(f"{name} is not a run of awl alone under the setup {board_setup.NAME} (scripts/side.py makes the pages of a paired run from its one file)")
    if lost := [t for t in tasks if t not in {r["task"] for r in rows if r["status"] in ab.SCORED}]:
        raise ab.Refused(f"{name} has no verdict on {', '.join(lost)}")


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
    p.add_argument("--first-job", type=int, help="with --setup by default the next free number")
    p.add_argument("--go-on", action="store_true", help="with --setup: accept the experiment of this name if it is the same one")
    p.add_argument("--beside", metavar="NAME", help="with --setup and --tasks: awl's run that this one is to be put beside; it must have a verdict on every task")
    p.add_argument("--env", nargs="+", default=[], help="awl's settings, AWL_NAME=VALUE")
    p.add_argument("--against", nargs="+", default=None, choices=[a for a in ab.AGENTS if a != "pi-board"], help="default: pi")
    p.add_argument("--harness", nargs="+", choices=("awl", "pi"), help="with --setup: who runs (default: awl)")
    p.add_argument("--setup", choices=[board_setup.NAME])
    p.add_argument("--set", choices=("tb", "swe", "full", "sample", "wide20", "check"), help="the tasks, with --setup")
    p.add_argument("--window", nargs="+", default=[], help="HARNESS=TOKENS: the window it is told, by default the served one")
    p.add_argument("--server", type=Path, help="with --setup: the file with the engine's arguments, for the rules (scripts/local-llm.sh gives it)")
    p.add_argument("--web", type=Path, metavar="LIST", help="with --set tb: the run has the web filter with this list (scripts/web_filter.py list)")
    p.add_argument("--rounds", type=int, help="default: 3, or 1 with --setup")
    p.add_argument("--awl-repo", type=Path, default=Path(os.environ.get("AWL_REPO") or Path.home() / "Dev/awl"), help="repository that holds COMMIT (default: AWL_REPO, else ~/Dev/awl)")
    p.add_argument("--tasks", type=Path, help="default: tasks/wide20.txt")
    p.add_argument("--lab", type=Path, default=ROOT, help="harness-lab checkout with jobs/ and cache/")
    o = p.parse_intermixed_args(argv)
    if o.setup and (o.against or o.window or bool(o.set) == bool(o.tasks)):
        p.error("--setup takes --set or --tasks, --harness in place of --against, and sets the window itself")
    if not o.setup and (o.set or o.harness or o.go_on or o.beside):
        p.error("--set, --harness, --go-on and --beside go with --setup")
    if o.web and o.set != "tb":
        p.error("--web goes with --set tb")
    if not o.setup and o.first_job is None:
        p.error("--first-job is needed")
    if o.setup and o.env:
        p.error("--setup takes no --env: each harness keeps its shipped defaults")
    if o.set == "check" and (o.harness not in (None, ["awl"]) or o.rounds not in (None, 1)):
        p.error("--set check is for awl alone, one attempt at each task")
    if o.beside and not o.tasks:
        p.error("--beside goes with --tasks")
    who = sorted(set(o.harness or ["awl"])) if o.setup else ["awl", *(o.against or ["pi"])]
    if ("awl" in who) != bool(o.commit) or o.env and "awl" not in who:
        p.error("BINARY, COMMIT and --env are for awl, and awl needs the first two")
    o.against, o.rounds = [x for x in who if x != "awl"], o.rounds or (1 if o.setup else 3)
    try:
        if why := ab.adapter_problem((ab.awl_repo() / "arena/harbor/awl_agent.py").read_text()):
            raise ab.Refused(why + ab.NEWER)  # before anything is written: ab.py would refuse to run it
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
        draw = release_check.drawn(o.lab.resolve(), commit) if o.set == "check" else None
        tasks = release_check.tasks(draw) if draw else board_setup.tasks(o.lab.resolve(), o.set) if o.set else read_list(o.tasks or ROOT / "tasks/wide20.txt")
        tasks = board_setup.ordered(tasks) if o.setup else tasks
        lab = o.lab.resolve()
        if draw and (gone := [t for t in tasks if not (board_setup.folder(lab, t) / "task.toml").is_file()]):
            raise ab.Refused(f"not in cache/: {', '.join(gone)} (scripts/board_setup.py prepare)")
        if o.beside:
            beside(lab, o.beside, tasks)
        known = earlier(lab)
        how = dict(rules=rules(tasks, o.rounds, o.against))
        if o.setup:
            purpose = "check" if draw else "causes" if o.tasks else "shakedown" if o.set in board_setup.LISTS else None
            web = json.loads(o.web.read_text()) if o.web else None
            told = [awl_settings(o.awl_repo.expanduser(), commit)] if awl else []
            how = dict(setup=o.setup, rules=check_rules(tasks, draw, known, told, o.server) if draw else board_rules(tasks, o.rounds, who, purpose, known, [*told, *([PI_SETTINGS] if o.against else [])], o.server, web), **(dict(purpose=purpose) if purpose else {}))
        exp = dict(name=o.name, model="muse-glimmer-1.5", effort=board_setup.EFFORT if o.setup else "xhigh", first_job=next_job(lab) if o.first_job is None else o.first_job,
                   earlier={t: known[t] for t in tasks if t in known}, **how, tasks=tasks * o.rounds,
                   arms=[*awl, *(dict(label=a, agent="pi-board" if o.setup else a, env={"WINDOW": windows[a]} if a in windows else {}) for a in o.against)])
        file = lab / "scorecard/filled" / f"{o.name}.json"
        if o.go_on and goes_on(file, exp):
            print(f"{file}\nwritten before; goes on")
            return 0
        file.parent.mkdir(parents=True, exist_ok=True)
        if awl and not (patch := ab.source(awl[0])).exists():
            patch.write_text(f"commit {commit}\n")
        with open(file, "x") as f:
            json.dump(exp, f, indent=1)
            f.write("\n")
        try:
            ab.claim(ab.load(file, lab), lab)  # from now on, wherever the file is kept until it runs
        except (ab.Refused, OSError):
            file.unlink()
            raise
        last = exp["first_job"] + len(exp["tasks"]) * len(exp["arms"]) - 1
        print(f"{file}\n{said if awl else 'without awl'}; {len(tasks)} tasks, {o.rounds} rounds, {len(exp['arms'])} arms, jobs {exp['first_job']} to {last}")
        return 0
    except (ab.Refused, OSError, ValueError) as e:
        print(f"versus: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
