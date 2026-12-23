#!/usr/bin/env python3
"""Targets from the public leaderboard: what the other harnesses score on our task lists. No model requests.

  scripts/board.py [LIST ...] [--jobs LABEL=JOB ...] [--lab DIR] [--detail MODEL ...]
  scripts/board.py --anchor EXPERIMENT.json [--detail Qwen4-35B-A3B-FP8] [--lab DIR]

LIST: a file in tasks/ without .txt, or `all` for the 87 Terminal-Bench tasks the board scores (the default).
1. The ladder: every model and effort on the board, ordered by its best complete harness.
2. Per --detail model (Qwen4 and Inkling 2 Mini by default): token cost and the overall score at 100/0, 70/30 (the board's default), 50/50 and 0/100.
3. With --jobs: where each local job stands. Repeat a label to give it several jobs.
--anchor: a local comparison with Pi (scripts/versus.py) on the public column's model. Pi's public score minus its local one is what the
smaller local model and the local setup cost together. Added to awl's local score it gives a range for awl on the board, not a score.
"""
import argparse
import csv
import gzip
import hashlib
import random
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

import ab
from score import read_list

ROOT = Path(__file__).resolve().parents[1]
FILE = "cache/board-v0.1.20/trials.csv.gz"
SHA256 = "c63b5d2e2ecf0be40b512981e3a3448843b146291535c667c966b4bca6ff7ba6"
TB, SWE = "terminal-bench-2.1", "deep-swe"
NAMED = ("goose", "oppi", "opencode", "mini-swe-agent", "openhands-sdk", "pi")
WEIGHTS = (100, 70, 50, 0)  # 70 is the board's default
EPS = 1e-9  # equal means of thirds can differ in the last bit
PRICE = (0.15, 0.03, 0.5)  # the ratios the board derives its endpoint prices with, and ab.py's default
WARNING = ("Public rows ran other models than the local jobs. They set a bar. Clearing it is not proof that a harness "
           "is better: that needs the other harnesses on the same model.")


def snapshot(lab):
    path = lab / FILE
    if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != SHA256:
        raise ab.Refused("missing or changed public snapshot, see README")
    with gzip.open(path, "rt", newline="") as fp:
        return read(csv.DictReader(fp))


def read(rows):
    """{(model, effort): {harness: {(benchmark, task): [(passed, units, dollars)]}}}, scored attempts only."""
    cells, seen = defaultdict(lambda: defaultdict(lambda: defaultdict(list))), set()
    for r in rows:
        if r["verdict"] == "infra-excluded":
            continue
        key = tuple(r[k] for k in ("model", "effort", "harness", "benchmark", "task", "attempt"))
        if r["attempt"] not in ("1", "2", "3") or key in seen or r["verdict"] not in ("pass", "fail"):
            raise ValueError("unexpected or duplicate attempt")
        seen.add(key)
        units = dollars = None  # a few public trials have no token counts: scored, but left out of the cost
        if r["input_tokens"]:
            units = sum(ab.cost(dict(prompt=int(r["input_tokens"]), cached=int(r["cached_tokens"] or 0),
                                     tokens=int(r["output_tokens"] or 0)), PRICE))
            dollars = float(r["cost_usd"] or 0)
        cells[r["model"], r["effort"]][r["harness"]][r["benchmark"], r["task"]].append((r["verdict"] == "pass", units, dollars))
    return cells


def standings(cell, tasks):
    """Every harness with a scored attempt on every task: means over a task's attempts, then over tasks."""
    out = {}
    for harness, by in cell.items():
        if all(by.get(t) for t in tasks):
            costs = [[[x[i] for x in by[t] if x[i] is not None] for t in tasks] for i in (1, 2)]
            out[harness] = dict(score=mean(mean(x[0] for x in by[t]) for t in tasks),
                                cost=mean(map(mean, filter(None, costs[0]))) if any(costs[0]) else None,
                                dollars=mean(map(mean, filter(None, costs[1]))) if any(costs[1]) else None)
    return out


def ceiling(cell, tasks):
    """Tasks that at least one harness solved on at least one attempt."""
    return sum(any(x[0] for by in cell.values() for x in by.get(t, ())) for t in tasks)


def ladder(cells, scopes):
    """Rungs from the lowest to the highest best score. `scopes`: task lists whose means are averaged (macro = 2)."""
    expected = len({h for cell in cells.values() for h in cell})
    rungs = []
    for (model, effort), cell in cells.items():
        parts = [standings(cell, tasks) for tasks in scopes]
        scores = {h: mean(p[h]["score"] for p in parts) for h in parts[0] if all(h in p for p in parts)}
        if scores:
            best = max(scores.values())
            rungs.append(dict(name=f"{model.split('/')[-1]} {effort}", scores=scores, best=best, median=median(scores.values()),
                              leaders=sorted(h for h, v in scores.items() if v == best), partial=len(scores) < expected,
                              coverage=f"{len(scores)}/{expected}"))
    return sorted(rungs, key=lambda r: (r["best"], r["name"]))


def place(rungs, score):
    """The highest rung whose best harness the score beats, and the lowest it does not. A tie is not a win."""
    cleared = [r for r in rungs if score > r["best"] + EPS]
    left = [r for r in rungs if r not in cleared]
    return (cleared[-1] if cleared else None), (left[0] if left else None)


def label(rung):
    return rung["name"] + (f" ({rung['coverage']} harnesses)" if rung["partial"] else "")


def pct(x):
    return "-" if x is None else f"{100 * x:.1f}"


def ladder_text(title, rungs):
    out = [f"### Ladder: {title}", "", "| Rung | Harnesses | Best | By | Median | goose | oppi | opencode |",
           "|---|---:|---:|---|---:|---:|---:|---:|"]
    for r in reversed(rungs):
        out.append(f"| {r['name']} | {r['coverage']}{' INCOMPLETE' if r['partial'] else ''} | {pct(r['best'])} | "
                   + ", ".join(r["leaders"]) + f" | {pct(r['median'])} | "
                   + " | ".join(pct(r["scores"].get(h)) for h in ("goose", "oppi", "opencode")) + " |")
    return "\n".join(out)


def field(group):
    """Overall per harness at every weight, against the best and the cheapest in the group."""
    group = {h: x for h, x in group.items() if x["cost"]}
    best, cheapest = max(x["score"] for x in group.values()), min(x["cost"] for x in group.values())
    return {h: ab.overall(x["score"], x["cost"], best, cheapest, WEIGHTS) for h, x in group.items()}


def detail_text(title, cell, tasks, local):
    group = standings(cell, tasks)
    marks = field(group)
    top = {w: max(marks, key=lambda h: marks[h][w]) for w in WEIGHTS}
    show = sorted({*top.values(), *(h for h in NAMED if h in group)}, key=lambda h: -marks[h][70])
    out = [f"### {title}", "", f"Ceiling: {ceiling(cell, tasks)} of {len(tasks)} tasks solved by any harness on any attempt. "
           + "Best at " + ", ".join(f"{w}/{100 - w}: {top[w]}" for w in WEIGHTS) + ".", "",
           "| Harness | Score % | Units/trial | $/trial | 100/0 | 70/30 | 50/50 | 0/100 |", "|---|" + "---:|" * 7]
    for h in show:
        x = group[h]
        out.append(f"| {h} | {pct(x['score'])} | {x['cost']:.0f} | {x['dollars']:.4f} | "
                   + " | ".join(f"{marks[h][w]:.1f}" for w in WEIGHTS) + " |")
    mid = [median(x[k] for x in group.values() if x[k] is not None) for k in ("score", "cost", "dollars")]
    out.append(f"| median of {len(group)} | {pct(mid[0])} | {mid[1]:.0f} | {mid[2]:.4f} | "
               + " | ".join(f"{median(m[w] for m in marks.values()):.1f}" for w in WEIGHTS) + " |")
    for name, arm in local.items():
        if arm["complete"]:
            joined = field({**group, name: arm})
            ranks = [f"{joined[name][w]:.1f} (#{1 + sum(m[w] > joined[name][w] + EPS for m in joined.values())})" for w in WEIGHTS]
            out.append(f"| LOCAL {name}, other model | {pct(arm['score'])} | {arm['cost']:.0f} | - | " + " | ".join(ranks) + " |")
    return "\n".join(out)


def local_text(rungs, local, tasks):
    out = []
    for name, arm in local.items():
        if not arm["complete"]:
            out.append(f"- {name}: not placed, covers {arm['tasks']} of {len(tasks)} tasks")
            continue
        won, nxt = place(rungs, arm["score"])
        out.append(f"- {name}: {pct(arm['score'])}% ({arm['solves']}/{arm['trials']} trials, {arm['cost']:.0f} units/trial). "
                   + (f"Clears {label(won)} at {pct(won['best'])}. " if won else "Clears no rung. ")
                   + (f"Next: {label(nxt)} at {pct(nxt['best'])}." if nxt else "No rung is left."))
    return "\n".join(["Local jobs on this list:", *out]) if out else "Local jobs on this list: none"


def anchor_text(cell, column, rows, tasks, ref="pi", own="awl", rounds=10000):
    """What `own` might score on the board, if it loses as much as `ref` does from the public setup to the local one."""
    local = {x: {t: [r["passed"] for r in rows if r["arm"] == x and r["task"] == t and r["status"] in ab.SCORED] for t in tasks} for x in (own, ref)}
    public = {h: {t: [int(x[0]) for x in by.get((TB, t), ())] for t in tasks} for h, by in cell.items()}
    show = [h for h in ("pi", "oppi", "goose", "mini-swe-agent", "opencode", "codex") if h in public]
    of = lambda xs: f"{sum(xs)}/{len(xs)}" if xs else "-"
    out = [f"## {own} against {ref}: here and on the public {column} column", "",
           "| Task | " + " | ".join([f"{own} here", f"{ref} here", *(f"{h} public" for h in show)]) + " |", "|---|" + "---:|" * (2 + len(show))]
    for t in tasks:
        out.append(f"| {t} | " + " | ".join([of(local[own][t]), of(local[ref][t]), *(of(public[h][t]) for h in show)]) + " |")
    use = [t for t in tasks if local[own][t] and local[ref][t] and public[ref][t]]
    score = lambda by: mean(mean(by[t]) for t in use)
    if len(use) < ab.MIN_TASKS:
        return "\n".join(out + ["", f"No estimate from {len(use)} tasks with results on both sides."])
    out.append(f"| mean over {len(use)} tasks, % | " + " | ".join(pct(score(by)) if all(by[t] for t in use) else "-" for by in (local[own], local[ref], *(public[h] for h in show))) + " |")
    now, rng, drawn = score(local[own]) + score(public[ref]) - score(local[ref]), random.Random(0), []
    for _ in range(rounds):  # whole tasks, and within them the attempts
        s = 0
        for t in (rng.choice(use) for _ in use):
            s += sum(sign * mean(rng.choices(by[t], k=len(by[t]))) for sign, by in ((1, local[own]), (1, public[ref]), (-1, local[ref])))
        drawn.append(min(1, max(0, s / len(use))))
    drawn.sort()
    lo, hi = drawn[int(0.025 * rounds)], drawn[int(0.975 * rounds) - 1]
    ranks = [1 + sum(score(by) > x + EPS for h, by in public.items() if all(by[t] for t in use)) for x in (hi, lo)]
    return "\n".join(out + ["", f"{ref} scores {100 * (score(public[ref]) - score(local[ref])):+.1f} points more in public than here: the smaller model and the other setup together.",
                            f"With the same shift {own} would lie between {pct(lo)}% and {pct(hi)}% on these {len(use)} tasks (95%, middle {pct(min(1, max(0, now)))}%), "
                            f"which is place {ranks[0]} to {ranks[1]} among the public harnesses.",
                            f"This is an estimate and not a score of {own}: it takes for granted that both harnesses lose alike, and these tasks were seen while {own} was tuned."])


def names(lab_tasks, stage):
    if stage != "all":
        return read_list(lab_tasks / f"{stage}.txt")
    skip = read_list(lab_tasks / "exclude-from-board-cell.txt")
    return [t for t in read_list(lab_tasks / "terminal-bench-2.1.txt") if t not in skip]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("lists", nargs="*", metavar="LIST")
    p.add_argument("--jobs", nargs="+", default=[], metavar="LABEL=JOB")
    p.add_argument("--lab", type=Path, default=ROOT, help="harness-lab checkout with jobs/ and cache/")
    p.add_argument("--anchor", type=Path, metavar="EXPERIMENT")
    p.add_argument("--detail", nargs="*", default=["Qwen4-35B-A3B-FP8", "Inkling-2-Mini"], metavar="MODEL")
    o = p.parse_intermixed_args(argv)
    try:
        cells = snapshot(o.lab)
        if o.anchor:
            exp, rows = ab.measured(o.anchor, o.lab.resolve())
            column = [(k, c) for k, c in cells.items() if k[0].split("/")[-1] == o.detail[0]]
            if len(column) != 1 or exp["effort"] != column[0][0][1] or not {"awl", "pi"} <= {a["label"] for a in exp["arms"]}:
                raise ab.Refused(f"--anchor needs one public column {o.detail[0]} at the experiment's effort {exp['effort']}, and the arms awl and pi")
            print(anchor_text(column[0][1], " ".join(column[0][0]), rows, list(dict.fromkeys(exp["tasks"]))))
            return 0
        rows = ab.job_rows(o.jobs, o.lab / "jobs") if o.jobs else []
        for arm in {r["arm"] for r in rows}:
            if len(builds := {r["sha256"] for r in rows if r["arm"] == arm and r["sha256"]}) > 1:
                raise ab.Refused(f"label {arm} mixes builds: {', '.join(sorted(builds))}")
        print("# Targets from the public board, v0.1.20\n")
        print(WARNING + " Public scores are means of up to three attempts per task, and the best of 25 is a lucky pick. "
              "A rung with fewer harnesses than the board has is marked INCOMPLETE.\n")
        print("1 unit is 1,000 uncached input tokens at in:cached:out = 0.15:0.03:0.5, the ratio behind both detailed models' "
              "prices. Dollar prices and tokenizers differ between models, so compare dollars only within one model. "
              "100/0 is score only, 0/100 cost only. A local row is ranked as if it had joined that model's field.")
        for stage in o.lists or ["all"]:
            plain = names(ROOT / "tasks", stage)
            tasks = [(TB, t) for t in plain]
            mine = [r for r in rows if r["task"] in plain]
            local = ab.board(mine, plain, PRICE)
            title = f"{stage}, {len(tasks)} Terminal-Bench tasks"
            rungs = ladder(cells, [tasks])
            print("\n## " + title + "\n\n" + ladder_text(title, rungs) + "\n\n" + local_text(rungs, local, tasks))
            for (model, effort), cell in cells.items():
                if model.split("/")[-1] in o.detail:
                    print("\n" + detail_text(f"{model.split('/')[-1]} {effort}, {stage}", cell, tasks, local))
        full = [(TB, t) for t in names(ROOT / "tasks", "all")]
        swe = sorted({t for cell in cells.values() for by in cell.values() for t in by if t[0] == SWE})
        print("\n## Public only\n\nNo local job covers these.\n\n" + ladder_text(f"DeepSWE v1.1, {len(swe)} tasks", ladder(cells, [swe])))
        print("\n" + ladder_text("board headline, the mean of Terminal-Bench and DeepSWE", ladder(cells, [full, swe])))
        return 0
    except (ab.Refused, OSError, ValueError) as e:
        print(f"board: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
