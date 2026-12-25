#!/usr/bin/env python3
"""The tasks of a release check: 14 that the awl release's own commit draws, from two datasets awl was not developed with. No model requests.

  scripts/release_check.py draw COMMIT            print the whole order and write down the drawn tasks. COMMIT: all 40 digits
  scripts/release_check.py oracle NAME [TASK ...]   does each drawn task's own reference solution pass here? NAME goes into the names of the jobs
  scripts/release_check.py replace TASK REASON    the next task of the same group in place of one whose reference solution does not pass here:
                                                  it was graded and failed in 2 runs of oracle, or 3 runs of it gave no verdict

Every eligible task (tasks/release-*.txt) is sorted by the SHA-256 of "COMMIT/PART/TASK". PART is terminal-bench-4.1 or
swebench-multilingual. The first 4 of Terminal-Bench 4.1 are drawn, and of SWE-bench Multilingual the first 2 of each language. There is no
second draw. oracle and replace work on the last draw, or on that of --commit. `scripts/local-llm.sh check NAME BINARY COMMIT` runs awl on
the tasks, and from then on none can be replaced.
"""
import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import ab
import board_setup

ROOT = Path(__file__).resolve().parents[1]
TB4, ML = "terminal-bench-4.1", "swebench-multilingual"  # each PART of the draw
COUNT = {TB4: 4, ML: 2}  # drawn from each group
PASSES, FAILS = "passes", "fails"  # any other outcome of a reference solution begins with "no verdict"
FAILED, UNGRADED = 2, 3  # so many oracle runs that failed, or that gave no verdict, let a task be replaced


def eligible():
    """{(part, group): its tasks}. A group is a language of SWE-bench Multilingual, or all of Terminal-Bench 4.1."""
    out = {}
    for part in COUNT:
        for line in board_setup.read(ROOT / f"tasks/release-{part}.txt"):
            task, _, language = line.partition(" ")
            out.setdefault((part, language), []).append(task)
    return out


def order(commit):
    """The same groups, each in the order that this commit gives."""
    return {(part, group): sorted(tasks, key=lambda t: hashlib.sha256(f"{commit}/{part}/{t}".encode()).hexdigest()) for (part, group), tasks in eligible().items()}


def place(lab, commit):
    return lab / "scorecard/filled/draws" / f"{commit}.json"


def save(lab, draw):
    file = place(lab, draw["commit"])
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_suffix(".tmp")
    tmp.write_text(json.dumps(draw, indent=1) + "\n")
    os.replace(tmp, file)


def drawn(lab, commit=None):
    """The draw of this commit, or the last one that was made."""
    files = [place(lab, commit)] if commit else sorted(place(lab, "x").parent.glob("*.json"), key=lambda f: json.loads(f.read_text())["number"])
    if not files or not files[-1].is_file():
        raise ab.Refused(f"nothing is drawn for {commit or 'any commit'} (scripts/release_check.py draw COMMIT)")
    return json.loads(files[-1].read_text())


def tasks(draw):
    return [t for g in draw["groups"] for t in g["tasks"]]


def make(lab, commit):
    """Write the draw down, once. The same commit gives the same draw, and one that was changed by replace() stays."""
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ab.Refused("the draw needs all 40 digits of the release's commit (git rev-parse)")
    if place(lab, commit).is_file():
        return drawn(lab, commit)
    groups = [dict(part=part, group=group, tasks=names[:COUNT[part]]) for (part, group), names in order(commit).items()]
    draw = dict(commit=commit, number=len(list(place(lab, commit).parent.glob("*.json"))) + 1, groups=groups, replaced=[], oracle={})
    save(lab, draw)
    return draw


def outcomes(draw, task):
    """What each oracle run on the task came to, in order."""
    return [x["outcome"] for x in draw["oracle"].get(task, [])]


def solution_said(draw, task):
    return f"{task}: {', '.join(outcomes(draw, task)) or 'not run'}"


def harness(trial):
    """The agent of a trial, also of one that is still running."""
    for file, get in (("result.json", lambda d: d["agent_info"]["name"]), ("config.json", lambda d: d["agent"].get("name") or d["agent"]["import_path"])):
        try:
            return get(json.loads((trial / file).read_text()))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return None


def ran(lab, draw):
    """A job in which a model was asked about any of these tasks, whatever for, or None. By the runner's own files and by the trials in jobs/."""
    for file in sorted((lab / "scorecard/filled").glob("ab-*.json")):
        for row in json.loads(file.read_text()):
            if row.get("task") in tasks(draw):
                return row["job"]
    for task in tasks(draw):
        ours = {x["job"] for x in draw["oracle"].get(task, [])}
        for trial in (lab / "jobs").glob(f"*/{task[:32].rstrip('_-')}__*/"):  # as Harbor names a trial
            job = trial.parent.name
            if job not in ours and harness(trial) not in ("oracle", "oracle_agent:Oracle"):
                return job
    return None


def replace(lab, draw, task, reason):
    group = next((g for g in draw["groups"] if task in g["tasks"]), None)
    if group is None:
        raise ab.Refused(f"{task} is not among the drawn tasks")
    if not reason.strip():
        raise ab.Refused("say why, in a few words")
    if name := ran(lab, draw):
        raise ab.Refused(f"the model has run on these tasks ({name}), so none can be replaced")
    said = outcomes(draw, task)
    if PASSES in said:
        raise ab.Refused(f"{task}: its reference solution passes here, and only a task whose own does not is replaced")
    if said.count(FAILS) < FAILED and len(said) - said.count(FAILS) < UNGRADED:
        raise ab.Refused(f"{solution_said(draw, task)}. A task is replaced after its reference solution failed in {FAILED} runs of scripts/release_check.py oracle, or after {UNGRADED} without a verdict")
    gone = {x["task"] for x in draw["replaced"]} | set(group["tasks"])
    new = next((t for t in order(draw["commit"])[group["part"], group["group"]] if t not in gone), None)
    if new is None:
        raise ab.Refused("no task of that group is left")
    group["tasks"][group["tasks"].index(task)] = new
    draw["replaced"].append(dict(task=task, by=new, oracle=said, reason=reason))
    save(lab, draw)
    return new


def verdict(jobs, job):
    """Whether the reference solution passed, in words that say nothing about it."""
    row = [p for p in (jobs / job).glob("*__*/result.json")]
    if len(row) != 1:
        return "no verdict: Harbor left no result"
    try:
        said = json.loads(row[0].read_text())
        reward = ((said.get("verifier_result") or {}).get("rewards") or {}).get("reward")
        if (reward or 0) >= 1:
            return PASSES
        if reward is None or ab.verifier_never_ran(row[0].parent):
            return f"no verdict: {(said.get('exception_info') or {}).get('exception_type') or 'the grader did not run'}"
    except (OSError, ValueError, AttributeError):
        return "no verdict: its result cannot be read"
    return FAILS


def launch(lab, job, task, lock):
    """Harbor's oracle in the environment that an agent gets. What it prints is not shown, since it may tell of the solution."""
    where = board_setup.folder(lab, task)
    env = {**os.environ, "PYTHONPATH": str(ROOT / "scripts"), "HLAB_HISTORY": board_setup.history(lab, task)}
    subprocess.run(["harbor", "run", "--yes", "--job-name", job, "--jobs-dir", str(lab / "jobs"), "-p", str(where.parent), "-n", "1", "-k", "1", "-r", "0", "-e", "docker",
                    *board_setup.harbor_args(lab, task), "-a", "oracle_agent:Oracle", "--ak", f"task_dir={where}", "-i", task],
                   cwd=lab, env=env, pass_fds=(lock.fileno(),), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def oracle(lab, draw, name, only=()):
    """A task that passed is not run again. Any other is, when the command is given again."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ab.Refused("NAME may hold letters, digits, _ and -")
    if unknown := set(only) - set(tasks(draw)):
        raise ab.Refused(f"not among the drawn tasks: {', '.join(sorted(unknown))}")
    if bad := [*ab.unpinned(lab, data=False), *board_setup.unpinned(tasks(draw))]:
        raise ab.Refused("\n".join(bad))
    if not (lab / "cache/gateway-net.yaml").is_file():
        raise ab.Refused("cache/gateway-net.yaml is missing (scripts/proxy-up.sh)")
    (lab / "jobs").mkdir(exist_ok=True)
    with open(lab / "jobs/wide10.lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ab.Refused("another batch owns the model slot (jobs/wide10.lock), and this would take the machine from it") from None
        if ab.other_harbor():
            raise ab.Refused("another harbor run is alive, and this would take the machine from it")
        for task in dict.fromkeys(only or tasks(draw)):
            if PASSES not in outcomes(draw, task):
                if why := ab.no_room(lab):
                    raise ab.Refused(why)
                stem = f"oracle-{name}-{task}"
                job = next(j for n in range(1, 1000) if not (lab / "jobs" / (j := stem + (f"-{n}" if n > 1 else ""))).exists())
                launch(lab, job, task, lock)
                draw["oracle"].setdefault(task, []).append(dict(job=job, outcome=verdict(lab / "jobs", job)))
                save(lab, draw)
                print(f"{task}: {outcomes(draw, task)[-1]} (jobs/{job})", flush=True)
            else:
                print(f"{task}: {PASSES}, seen before", flush=True)
    return all(PASSES in outcomes(draw, t) for t in only or tasks(draw))


def show(draw):
    out = []
    for (part, group), names in order(draw["commit"]).items():
        now = next(g["tasks"] for g in draw["groups"] if (g["part"], g["group"]) == (part, group))
        gone = {x["task"]: f" (replaced by {x['by']}: {x['reason']})" for x in draw["replaced"]}
        out += [f"{part}{' ' + group if group else ''}, {len(now)} of {len(names)}", *(f"{'*' if t in now else ' '} {i:3} {t}{gone.get(t, '')}" for i, t in enumerate(names, 1)), ""]
    return "\n".join([*out, "Drawn (*), and to be run:", *tasks(draw)])


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=("draw", "oracle", "replace"))
    p.add_argument("what", help="COMMIT, NAME or TASK")
    p.add_argument("more", nargs="*", help="oracle: only these tasks. replace: the reason")
    p.add_argument("--commit", help="oracle and replace: the draw of this commit (default: the last one)")
    p.add_argument("--lab", type=Path, default=ROOT, help="harness-lab checkout with jobs/ and cache/")
    o = p.parse_intermixed_args(argv)
    lab = o.lab.resolve()
    try:
        if o.command == "draw":
            draw = make(lab, o.what)
            print(show(draw) + f"\n\n{place(lab, o.what)}")
            return 0
        draw = drawn(lab, o.commit)
        if o.command == "oracle":
            return int(not oracle(lab, draw, o.what, o.more))
        print(f"{o.what} is replaced by {replace(lab, draw, o.what, ' '.join(o.more))}")
        return 0
    except (ab.Refused, OSError, ValueError) as e:
        print(f"release_check: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
