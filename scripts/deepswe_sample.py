#!/usr/bin/env python3
"""Choose the DeepSWE sample. tasks/deepswe-sample.txt is frozen: this shows how it was made.

  scripts/deepswe_sample.py [--lab DIR]   print the table and compare with tasks/deepswe-sample.txt; --write creates it

Reads each task's task.toml (language, repository) from cache/deep-swe and the public verdicts and times from DIR.
Never instructions, solutions or tests. Rule, fixed before the first draw:
1. Start from the 108 tasks the board scores. All have the same agent limit, 10800 s, so the limit cannot choose. Drop
   instead the tasks whose median public agent time over Qwen4 high and Inkling 2 Mini max is above MAX_MEDIAN.
2. Keep a signal (split.py: 4p(1-p) of the pass rate over all harnesses, averaged over both models) of MIN_SIGNAL or more.
3. Two tasks each for Go, Python and TypeScript, one from the easier and one from the harder half of the kept tasks by
   pass rate, and one each for Rust and JavaScript. That is 8.
4. Within each group take the first task by SHA-256 of SEED/task whose repository is not taken yet and whose image is
   at most MAX_IMAGE bytes compressed (TOO_BIG lists drawn tasks that were not).
"""
import argparse
import csv
import gzip
import hashlib
import sys
import tomllib
from pathlib import Path
from statistics import mean, median

import board
from score import read_list
from split import CELLS, MIN_SIGNAL

FILE = board.ROOT / "tasks/deepswe-sample.txt"
MAX_MEDIAN, MAX_IMAGE, SEED = 3600, 1_500_000_000, "hlab-deepswe-1"
TOO_BIG = ()
SLOTS = (("go", 2), ("python", 2), ("typescript", 2), ("rust", 1), ("javascript", 1))


def public(cells, seconds):
    """{task: (signal, pass rate, median agent seconds)} over the two cells."""
    out = {}
    for task in sorted({t for c in CELLS for by in cells[c].values() for b, t in by if b == board.SWE}):
        rates = [mean(x[0] for by in cells[c].values() for x in by.get((board.SWE, task), ())) for c in CELLS]
        out[task] = mean(4 * p * (1 - p) for p in rates), mean(rates), median(seconds[task])
    return out


def draw(facts, meta, too_big=TOO_BIG, seed=SEED):
    """[(task, language, group)]. `facts`: see public(). `meta`: {task: (language, repository)}."""
    kept = [t for t, (signal, _, s) in facts.items() if s <= MAX_MEDIAN and signal >= MIN_SIGNAL]
    out, repos = [], set()
    for language, slots in SLOTS:
        pool = sorted((t for t in kept if meta[t][0] == language), key=lambda t: (-facts[t][1], t))
        half = (len(pool) + 1) // 2
        for group, tasks in ((("easier", pool[:half]), ("harder", pool[half:])) if slots == 2 else (("any", pool),)):
            for t in sorted(tasks, key=lambda t: hashlib.sha256(f"{seed}/{t}".encode()).hexdigest()):
                if t not in too_big and meta[t][1] not in repos:
                    repos.add(meta[t][1])
                    out.append((t, language, group))
                    break
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--lab", type=Path, default=board.ROOT, help="harness-lab checkout with cache/board-v0.1.20")
    p.add_argument("--write", action="store_true")
    o = p.parse_args()
    cells, seconds = board.snapshot(o.lab), {}  # snapshot() also checks the file's hash
    with gzip.open(o.lab / board.FILE, "rt", newline="") as f:
        for r in csv.DictReader(f):
            if r["benchmark"] == board.SWE and (r["model"], r["effort"]) in CELLS and r["verdict"] != "infra-excluded" and r["agent_s"]:
                seconds.setdefault(r["task"], []).append(float(r["agent_s"]))
    facts, meta = public(cells, seconds), {}
    for t in facts:
        x = tomllib.loads((board.ROOT / "cache/deep-swe/tasks" / t / "task.toml").read_text())["metadata"]
        meta[t] = x["language"], x["repository_url"].removesuffix(".git")
    chosen = draw(facts, meta)
    print("| Task | Language | Half | Signal | Public pass % | Public median min |\n|---|---|---|---:|---:|---:|")
    for t, language, group in chosen:
        signal, rate, s = facts[t]
        print(f"| {t} | {language} | {group} | {signal:.2f} | {100 * rate:.0f} | {s / 60:.0f} |")
    kept = sum(s <= MAX_MEDIAN and signal >= MIN_SIGNAL for signal, _, s in facts.values())
    print(f"\n{len(facts)} tasks, {kept} kept, {len(chosen)} drawn")
    tasks = [t for t, *_ in chosen]
    if o.write:
        rule = "".join(f"# {x}".rstrip() + "\n" for x in __doc__.split("tests. ")[1].splitlines())
        with open(FILE, "x") as f:
            f.write(f"# Frozen. Chosen by scripts/deepswe_sample.py, seed {SEED}, from public data and metadata only.\n{rule}" + "\n".join(tasks) + "\n")
    elif not FILE.exists() or read_list(FILE) != tasks:
        print(f"{FILE.name} is missing or differs from the rule")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
