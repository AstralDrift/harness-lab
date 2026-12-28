"""Private intake. Only the behavior file comes from a grader reader."""
import argparse
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path

import diffgate
from score import read_list

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / "climbs/private"
CAUSES = ("guess", "weak-test", "oversight", "wrong-fact", "collision", "external", "unknown")
FIELDS = ("behavior", "decision", "known", "cause", "confidence")


def reserved():
    return {x for name in ("confirm", "heldout") for x in read_list(ROOT / f"tasks/{name}.txt")}


def eligible(task):
    if not isinstance(task, str) or not re.fullmatch("[A-Za-z0-9_-]+", task) or diffgate.task_pattern(reserved()).fullmatch(task):
        raise ValueError("ineligible task")
    return task


def plain(text, tasks):
    if (not isinstance(text, str) or not 5 <= len(text.strip()) <= 1200
            or re.search(r"[\d\x00-\x1f`{}=<>/\\_]|\b(assert|pytest|grader|solution|traceback)\b", text, re.I)
            or diffgate.task_pattern(set(tasks) | reserved()).search(text)):
        raise ValueError("use plain behavior and reasoning only, without names, code or literal values")
    return text.strip()


def view(item):
    task = eligible(item["task"])
    if item["cause"] not in CAUSES or item["confidence"] not in ("low", "medium", "high"):
        raise ValueError("unknown cause or confidence")
    return {k: plain(item[k], [task]) if k in FIELDS[:3] else item[k] for k in FIELDS}


def save(path, data, *, replace=False):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as f:
        tmp = Path(f.name)
        try:
            json.dump(data, f, sort_keys=True, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
            if replace:
                tmp.replace(path)
            else:
                os.link(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    return path


def record(folder, result, note, analysis):
    if result.name != "result.json" or {"tests", "solution"} & set(result.resolve().parts):
        raise ValueError("expected finished Harbor result")
    raw = result.read_bytes()
    data = json.loads(raw)
    task = eligible(data["task_name"].split("/")[-1])
    reward = ((data.get("verifier_result") or {}).get("rewards") or {}).get("reward")
    start = (data.get("agent_execution") or {}).get("started_at")
    exc = (data.get("exception_info") or {}).get("exception_type")
    if (type(reward) not in (int, float) or not 0 <= reward < 1 or not start or not data.get("finished_at")
            or datetime.fromisoformat(start) > datetime.fromisoformat(data["finished_at"])
            or exc not in (None, "AgentTimeoutError")):
        raise ValueError("need a completed graded miss")
    if set(note) != {"behavior"} or set(analysis) != set(FIELDS[1:]):
        raise ValueError("grader reader supplies only behavior, analyst supplies remaining fields")
    key = hashlib.sha256(json.dumps([data.get("id"), task, start]).encode()).hexdigest()
    item = dict(task=task, result_sha256=hashlib.sha256(raw).hexdigest(), **note, **analysis)
    view(item)
    return save(folder / "misses" / (key + ".json"), item)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("result", "behavior", "analysis"):
        p.add_argument(name, type=Path)
    args = p.parse_args()
    print(record(PRIVATE, args.result, json.loads(args.behavior.read_text()), json.loads(args.analysis.read_text())).stem)
