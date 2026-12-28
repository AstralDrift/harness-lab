"""Paired, blinded decision replay. Keys and grades live outside the worker mounts."""
import hashlib
import json
import os
import shutil
import tempfile
import uuid
from pathlib import Path

import ab
import diffgate
import isolate
import misses


class Used(ValueError):
    """The one-use set was asked for this very change before, elsewhere."""


class Moved(ValueError):
    """The model server is no longer the one that the first decisions were asked on."""


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def snapshot(root):
    if not root.is_dir() or root.is_symlink():
        raise ValueError("missing clean project export")
    files = {}
    for p in root.rglob("*"):
        if p.is_symlink() or p.name in (".git", "solution", ".env") or not (p.is_dir() or p.is_file()):
            raise ValueError("use a plain project export without links or grader material")
        if p.is_file():
            files[str(p.relative_to(root))] = [ab.sha256(p), p.stat().st_mode & 0o777]
    if not files:
        raise ValueError("empty project")
    return fingerprint(files)


def graded(project, place):
    """Whether the project holds every long line of one file of the task's tests or solution (of a patch, every line it adds)."""
    have = {line.strip() for p in project.rglob("*") if p.is_file() for line in p.read_text(errors="replace").splitlines()}
    for part in ("tests", "solution"):
        for p in (place / part).rglob("*"):
            lines = p.read_text(errors="replace").splitlines() if p.is_file() else ()
            if p.suffix in (".patch", ".diff"):
                lines = [x[1:] for x in lines if x.startswith("+") and not x.startswith("+++")]
            long = {x.strip() for x in lines if len(x.strip()) >= 20}
            if long and long <= have:
                return True
    return False


def question(text, task):
    """awl under test reads this, and nobody who changes awl does. So it may name code of the project, but no task or benchmark."""
    if (not isinstance(text, str) or not 10 <= len(text.strip()) <= 2000 or "\0" in text
            or diffgate.task_pattern({task} | misses.reserved()).search(text) or diffgate.BENCHMARK.search(text)):
        raise ValueError("a question has 10 to 2000 characters and names no task or benchmark")
    return text.strip()


def freeze(cases, place):
    """`place`: a task's name to its folder in the dataset, for the check that no grader file is in the project."""
    splits = {}
    out = []
    for case in cases:
        if set(case) != {"task", "split", "project", "question", "answer", "was_right"}:
            raise ValueError("invalid decision fields")
        task = misses.eligible(case["task"])
        part = case["split"]
        if part not in ("dev", "once") or splits.setdefault(task, part) != part:
            raise ValueError("split by task")
        if type(case["was_right"]) is not bool or case["answer"] not in ("yes", "no"):
            raise ValueError("expected original correctness and private binary answer")
        project = Path(case["project"]).resolve()
        seen = snapshot(project)
        if graded(project, place(task)):
            raise ValueError("the project holds a file of the task's tests or solution: export it as it was before the work")
        out.append(dict(case, project=str(project), snapshot=seen, question=question(case["question"], task)))
    for part in ("dev", "once"):
        keys = {right: {x["answer"] for x in out if x["split"] == part and x["was_right"] is right} for right in (True, False)}
        if not keys[True] or not keys[False]:
            raise ValueError("both sets need previous successes and mistakes")
        if any(keys[True] == {key} for key in keys[False]):
            raise ValueError("always giving one answer would pass: each set needs a previous success with the other answer")
    return out


def grade(old, new, key, was_right=False):
    """Only a past mistake can be fixed. A previous success that unchanged awl happens to miss today, and the change does not, is kept."""
    if new == "open":
        return "left_open"
    if old == key or was_right and new == key:
        return "kept_right" if new == key else "turned_wrong"
    return "fixed" if new == key else "still_wrong"


def bind(path, value):
    if not path.exists():
        misses.save(path, value)
    if json.loads(path.read_text()) != value:
        raise ValueError("changed frozen input or already consumed")


def replay(cases, part, binaries, folder, run, *, minimum=1, max_harm=0, early=False):
    todo = [x for x in cases if x["split"] == part]
    if len(binaries) != 2 or {x["was_right"] for x in todo} != {False, True}:
        raise ValueError("missing arms or controls")
    bind(folder / "plan.json", [fingerprint(todo), binaries, minimum, max_harm, early])
    counts = dict(fixed=0, still_wrong=0, left_open=0, turned_wrong=0, kept_right=0, harm=0, pairs=0)
    for i, case in enumerate(todo):
        answers = {}
        for arm in ((1, 0) if i % 2 else (0, 1)):
            path = folder / f"{i}-{arm}.json"
            if not path.exists():
                with tempfile.TemporaryDirectory() as tmp:
                    tree = Path(tmp) / "project"
                    shutil.copytree(case["project"], tree, symlinks=True)
                    if snapshot(tree) != case["snapshot"]:
                        raise ValueError("project changed")
                    answer = run(binaries[arm], tree, case["question"])
                    if answer not in ("yes", "no", "open"):
                        raise ValueError("missing or malformed decision")
                    misses.save(path, answer)
            answers[arm] = json.loads(path.read_text())
            if answers[arm] not in ("yes", "no", "open"):
                raise ValueError("corrupt decision")
        key = case["answer"]
        counts[grade(answers[0], answers[1], key, case["was_right"])] += 1
        # What awl had right must be right with the change, whatever unchanged awl says today: else a change that always gives
        # one answer passes whenever unchanged awl misses the previous successes too.
        counts["harm"] += int(answers[1] != key and (answers[0] == key or case["was_right"]))
        counts["pairs"] += 1
        # Out of reach. But what fixed something is asked on: only the previous successes tell better odds from harm.
        if early and (counts["harm"] > max_harm or not counts["fixed"] and sum(not x["was_right"] for x in todo[i+1:]) < minimum):
            break
    counts["passed"] = counts["harm"] <= max_harm and counts["fixed"] >= minimum
    misses.save(folder / "summary.json", counts, replace=True)
    return counts


def local(c, binary, tree, prompt, *, seconds=300, evidence=None, run=None, logs=None, stand_in=None, tools=None):
    """Run one awl on a disposable project. It sees that and the `evidence` folder, if any. The caller owns the model slot.
    `run`: its name in the proxy's request log. `logs`: a folder that keeps what it printed. `stand_in`: Python to run in a dry run
    in place of awl, in the same box, with no model behind the relay. `tools`: awl's build tools, for a run that changes awl's source.
    Returns "timed out" or None. A failed run raises Infra, so that the climb tries again and stops after a few."""
    import climb
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        for name in ("state", "empty"):
            (home / name).mkdir()
        env = dict(AWL_URL=f"http://127.0.0.1:{isolate.PORT}", AWL_MODEL=c.conf["model"], AWL_KEY="local",
                   AWL_REASONING=c.conf["effort"], AWL_MAX_TOKENS="0", AWL_DEADLINE=str(seconds-20), AWL_MODE="auto", AWL_SANDBOX="off",
                   AWL_NETWORK="off", AWL_AGY="off", AWL_MCP="off", AWL_ACCOUNTS="off", XDG_STATE_HOME="/state",
                   XDG_CONFIG_HOME="/state/config", **(climb.ZIG if tools else {}))
        with isolate.Relay(home / "relay", None if c.dry else os.environ["HLAB_PROXY"], run or "lookup-" + uuid.uuid4().hex):
            argv = isolate.worker(["/usr/bin/python3", "-c", stand_in or "pass"] if c.dry else ["/opt/awl", "-p", prompt], etc=c.dir / "etc", tree=tree, evidence=evidence or home / "empty",
                                  state=home / "state", relay_dir=home / "relay", binary=binary, env=env, tools=tools)
            err = (logs or home) / "worker.log"
            code, why = isolate.run(argv, timeout=seconds, out=(logs or home) / "answer.md", err=err,
                                    poll=None if c.dry else lambda: "slot" if ab.other_harbor() else None)
            if why == "slot":
                raise climb.Busy("another harbor run started, so awl was stopped. Its work is redone later")
            if code:
                raise climb.Infra(f"awl exited with {code}: " + climb.one_line(c.clean(err.read_text(errors="replace")[-400:])))
            return why


def answer(tree):
    """A run that ended without a clear answer left the question open. That never helps a change: only a right answer counts."""
    file = tree / ".decision"
    if file.is_symlink() or not file.is_file() or file.stat().st_size > 64:
        return "open"
    word = file.read_text(errors="replace").strip().rstrip(".").lower()
    return word if word in ("yes", "no") else "open"


def lookup(c, binary, tree, question, stand_in=None):
    if (tree / ".decision").exists():
        raise ValueError("project already contains a reply")
    import climb
    try:
        late = local(c, binary, tree, "Answer only this decision. Inspect the project without implementing a fix. "
                     "Write only yes, no or open (insufficient evidence) into .decision. Question: " + question, stand_in=stand_in)
    except (climb.Infra, climb.Busy):
        if not (tree / ".decision").exists():
            raise
        late = None  # it answered before it failed or was stopped, and that answer stands: asking again could only replace it
    return "open" if late else answer(tree)


def rehearsal(todo):
    """A dry run's replies in the order replay() asks for them: the old mistakes are made again, and the change mends them all."""
    for i, case in enumerate(todo):
        key = case["answer"]
        old = key if case["was_right"] else {"yes": "no", "no": "yes"}[key]
        yield from (key, old) if i % 2 else (old, key)


def twice(c, work, note):
    """What `work` gives, or None when awl itself failed in it two times. A model that does not answer is not awl's fault: that raises Infra."""
    import climb
    for _ in range(2):
        try:
            return work()
        except climb.Infra as e:
            note(str(e))
            if problem := ab.reach(c.conf["model"]):
                raise climb.Infra(problem) from None


def paired(c, cases, part, folder, arms, minimum, deployment):
    import climb
    hashes = [ab.sha256(path) for path in arms]
    if part == "once":
        # One owner per frozen candidate, even across climb restarts and new names. The answers stay here too:
        # a climb whose folder was lost reads them again instead of asking again.
        used = (c.home if c.dry else misses.PRIVATE) / "used" / hashes[1]
        try:
            bind(used / "owner.json", [str(folder.resolve()), hashes, fingerprint(cases), deployment])
        except ValueError:
            raise Used("this change was already asked the one-use decisions, in another step or on another model server") from None
        folder = used
    bind(folder / "deployment.json", deployment)
    made_up = iter(rehearsal([x for x in cases if x["split"] == part]) if c.dry else ())
    def run(sha, tree, question):
        if c.dry:
            return lookup(c, arms[hashes.index(sha)], tree, question, f"open('.decision', 'w').write({next(made_up)!r})")
        with climb.slot(c.lab):
            binary = arms[hashes.index(sha)]
            def check(answered=False):
                if ab.sha256(binary) != sha:
                    raise ab.Refused("the binary changed between two decisions")
                current = ab.serving_id(c.conf["model"], c.conf["effort"])
                if not current and not answered:  # an answer is kept: the check before the next question finds a real change
                    raise climb.Infra("cannot verify serving configuration")
                if current and current != deployment:
                    raise Moved("the model server was started again or changed between two decisions")
            def note(error):
                with open(folder / "failed.jsonl", "a") as f:
                    f.write(json.dumps(dict(binary=sha, error=error)) + "\n")
            if (c.dir / "STOP").exists():  # only before a lookup: a finished answer is always kept
                raise ab.Refused("stop file found, stopped before the next decision")
            check()
            def ask():
                with tempfile.TemporaryDirectory() as tmp:  # a fresh project for each try
                    return lookup(c, binary, shutil.copytree(tree, Path(tmp) / "project"), question)
            answer = twice(c, ask, note)
            check(answered=answer is not None)
            return answer or "open"  # failed twice on a server that is there: no decision came of it
    return replay(cases, part, hashes, folder, run, minimum=minimum, early=True)
