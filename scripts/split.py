#!/usr/bin/env python3
"""Choose the confirm and held-out task lists. The lists in tasks/ are frozen: this shows how they were made.

  scripts/split.py [--lab DIR]           print the rule's table and compare with tasks/confirm.txt and heldout.txt
  scripts/split.py [--lab DIR] --write   write both files; refuses when they exist

Reads each task's task.toml (category, agent timeout) and the public verdicts. Never instructions, solutions or tests.
Rule, in order:
1. Start from the 87 tasks the board scores. Drop every task in the lists of SEEN, and the image and video tasks.
2. Drop tasks with an agent timeout above MAX_TIMEOUT: one trial could hold the GPU for hours.
3. Signal = 4p(1-p) of the pass rate p over all harnesses, averaged over Qwen4 high and Inkling 2 Mini max.
   1 is an even split, 0 is always or never solved. Keep MIN_SIGNAL and above (0.36 is p = 10% or 90%).
4. Within each category order by SHA-256 of SEED/task, then deal the tasks alternately to confirm and held-out.
"""
import argparse
import hashlib
import sys
import tomllib
from pathlib import Path
from statistics import mean

import board
from score import read_list

TASKS = board.ROOT / "tasks"
SEEN = ("smoke", "focus4", "wide10", "wide20", "development", "vision-check")
CELLS = (("Qwen/Qwen4-35B-A3B-FP8", "high"), ("thinkingmachines/Inkling-2-Mini", "max"))
MAX_TIMEOUT, MIN_SIGNAL, SEED = 3600, 0.36, "hlab-split-1"


def signal(cells, task):
    rates = [mean(x[0] for by in cells[c].values() for x in by[board.TB, task]) for c in CELLS]
    return mean(4 * p * (1 - p) for p in rates), mean(rates)


def deal(categories, seed=SEED):
    """{task: category} -> (confirm, held-out), as even as possible in every category and overall."""
    order = sorted(categories, key=lambda t: (categories[t], hashlib.sha256(f"{seed}/{t}".encode()).hexdigest()))
    return sorted(order[::2]), sorted(order[1::2])


def choose(cells, tasks, meta):
    """`meta`: {task: (category, agent timeout)}. Returns both lists and {task: (signal, pass rate)}."""
    kept = {t: signal(cells, t) for t in tasks if meta[t][1] <= MAX_TIMEOUT}
    kept = {t: s for t, s in kept.items() if s[0] >= MIN_SIGNAL}
    return (*deal({t: meta[t][0] for t in kept}), kept)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--lab", type=Path, default=board.ROOT, help="harness-lab checkout with cache/")
    p.add_argument("--write", action="store_true")
    o = p.parse_args()
    seen = {t for name in SEEN for t in read_list(TASKS / f"{name}.txt")}
    tasks = [t for t in board.names(TASKS, "all") if t not in seen]
    meta = {}
    for t in tasks:
        toml = tomllib.loads((o.lab / "cache/terminal-bench-2-1/tasks" / t / "task.toml").read_text())
        meta[t] = toml["metadata"]["category"], toml["agent"]["timeout_sec"]
    confirm, heldout, kept = choose(board.snapshot(o.lab), tasks, meta)
    print("| List | Task | Category | Timeout s | Signal | Public pass % |\n|---|---|---|---:|---:|---:|")
    for name, chosen in (("confirm", confirm), ("heldout", heldout)):
        for t in sorted(chosen, key=lambda t: (meta[t][0], t)):
            print(f"| {name} | {t} | {meta[t][0]} | {meta[t][1]:.0f} | {kept[t][0]:.2f} | {100 * kept[t][1]:.0f} |")
    print(f"\n{len(tasks)} unseen tasks, {len(kept)} kept. Dropped: " + ", ".join(t for t in tasks if t not in kept))
    for name, chosen in (("confirm", confirm), ("heldout", heldout)):
        path = TASKS / f"{name}.txt"
        print(f"{name}: {len(chosen)} tasks, mean public pass rate {100 * mean(kept[t][1] for t in chosen):.0f}%")
        if o.write:
            with open(path, "x") as f:
                f.write(f"# Frozen. Chosen by scripts/split.py, seed {SEED}. Never tune on these tasks.\n" + "\n".join(chosen) + "\n")
        elif not path.exists() or read_list(path) != chosen:
            print(f"{path.name} is missing or differs from the rule")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
