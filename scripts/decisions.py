"""Paired, blinded decision replay. Keys and grades live outside the worker mounts."""
import hashlib
import json
import os
import shutil
import tempfile
import uuid
from pathlib import Path

import ab
import isolate
import misses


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


def freeze(cases):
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
        out.append(dict(case, project=str(project), snapshot=snapshot(project),
                        question=misses.plain(case["question"], [task])))
    for part in ("dev", "once"):
        if {x["was_right"] for x in out if x["split"] == part} != {True, False}:
            raise ValueError("both sets need previous successes and mistakes")
    return out


def grade(old, new, key):
    if new == "open":
        return "left_open"
    if old == key:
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
        counts[grade(answers[0], answers[1], key)] += 1
        counts["harm"] += int(answers[0] == key and answers[1] != key)
        counts["pairs"] += 1
        if early and (counts["harm"] > max_harm or counts["fixed"] + len(todo)-i-1 < minimum):
            break
    counts["passed"] = counts["harm"] <= max_harm and counts["fixed"] >= minimum
    misses.save(folder / "summary.json", counts, replace=True)
    return counts


def local(c, binary, tree, prompt, output, *, seconds=300, evidence=None):
    """The caller owns the model slot. Only the disposable project is visible."""
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        for name in ("state", "empty"):
            (home / name).mkdir()
        env = dict(AWL_URL=f"http://127.0.0.1:{isolate.PORT}", AWL_MODEL=c.conf["model"], AWL_KEY="local",
                   AWL_REASONING=c.conf["effort"], AWL_DEADLINE=str(seconds-20), AWL_MODE="auto", AWL_SANDBOX="off",
                   AWL_NETWORK="off", AWL_AGY="off", AWL_MCP="off", AWL_ACCOUNTS="off", XDG_STATE_HOME="/state",
                   XDG_CONFIG_HOME="/state/config")
        with isolate.Relay(home / "relay", os.environ["HLAB_PROXY"], "lookup-" + uuid.uuid4().hex):
            argv = isolate.worker(["/opt/awl", "-p", prompt], etc=c.dir / "etc", tree=tree, evidence=evidence or home / "empty",
                                  state=home / "state", relay_dir=home / "relay", binary=binary, env=env)
            code, why = isolate.run(argv, timeout=seconds, out=home / "stdout", err=home / "stderr")
            if code or why:
                raise ab.Refused("local work interrupted or failed")
        if output:
            return output(tree)


def lookup(c, binary, tree, question):
    def read(project):
        file = project / ".decision"
        if file.is_symlink() or not file.is_file() or file.stat().st_size > 32:
            raise ValueError("missing decision")
        return file.read_text().strip()
    if (tree / ".decision").exists():
        raise ValueError("project already contains a reply")
    return local(c, binary, tree, "Answer only this decision. Inspect the project without implementing a fix. "
                 "Write only yes, no or open (insufficient evidence) into .decision. Question: " + question, read)


def paired(c, cases, part, folder, arms, minimum, deployment):
    import climb
    hashes = [ab.sha256(path) for path in arms]
    if part == "once":
        # One owner per frozen candidate, even across climb restarts and new names.
        bind(misses.PRIVATE / "used" / (hashes[1] + ".json"),
             [str(folder.resolve()), hashes, fingerprint(cases), deployment])
    bind(folder / "deployment.json", deployment)
    def run(sha, tree, question):
        with climb.slot(c.lab):
            binary = arms[hashes.index(sha)]
            def check():
                if ((c.dir / "STOP").exists() or ab.sha256(binary) != sha
                        or not deployment or ab.serving_id(c.conf["model"], c.conf["effort"]) != deployment):
                    raise ab.Refused("stopped or decision deployment changed")
            check()
            answer = lookup(c, binary, tree, question)
            check()
            return answer
    return replay(cases, part, hashes, folder, run, minimum=minimum, early=True)
