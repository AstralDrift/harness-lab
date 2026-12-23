#!/usr/bin/env python3
"""Each harness's score as the public local model board counts it, next to Pi's published row on the same model.

  scripts/index.py EXPERIMENT.json [MORE.json ...] [--lab DIR]     scripts/versus.py --setup local-llm writes the experiments

Terminal-Bench 2.1: solved of 88, with a t interval. DeepSWE v1.0: solved of 113, with a Wilson interval. The index is their mean.
A task that is still without a verdict after one more try is not solved. With several attempts a task counts with their mean.
The same is given without the tasks awl was developed with. An experiment on tasks picked by hand gets no score.
It also writes LAB/jobs/pages/NAME/failures.md (the causes you fill in stay) and a page for each task that was not solved.
"""
import argparse
import math
import sys
from pathlib import Path

import ab
import board_setup
import records
import server

FLOOR = {"tb": 85, "swe": 110}  # tasks with a verdict that the board asks for
TITLE = {"tb": "Terminal-Bench 2.1", "swe": "DeepSWE v1.0"}
PUBLISHED = {"tb": board_setup.PUBLIC["tb"], "swe": board_setup.PUBLIC["deepswe"]}
# Variance of one attempt at a task, p(1-p): the mean over the 25 harnesses of the harness board's Qwen4 column, three attempts each.
LUCK = {"tb": 0.116, "swe": 0.173}


def t975(n):
    """Student's t, 97.5%, for n values, by the usual expansion around the normal distribution (right to 0.001 from 10 on)."""
    z, d = 1.959964, n - 1
    return z + (z**3 + z) / (4 * d) + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * d**2) + (3 * z**7 + 19 * z**5 + 17 * z**3 - 15 * z) / (384 * d**3)


def wilson(solved, n, z=1.959964):
    p, k = solved / n, z * z / n
    half = z * math.sqrt(p * (1 - p) / n + k / (4 * n)) / (1 + k)
    mid = (p + k / 2) / (1 + k)
    return 100 * p, 100 * (mid - half), 100 * (mid + half)


def student(scores):
    n = len(scores)
    p = sum(scores) / n
    half = t975(n) * math.sqrt(sum((x - p) ** 2 for x in scores) / (n - 1) / n)
    return 100 * p, 100 * (p - half), 100 * (p + half)


def interval(kind, scores):
    return student(scores) if kind == "tb" else wilson(sum(scores), len(scores))


def index(tb, swe):
    """The mean of the two, the distances to the bounds combined as independent errors."""
    mid = (tb[0] + swe[0]) / 2
    return mid, *(mid + s * math.hypot(tb[i] - tb[0], swe[i] - swe[0]) / 2 for i, s in ((1, -1), (2, 1)))


def published(kind):
    solved, n = PUBLISHED[kind]
    return interval(kind, [1] * solved + [0] * (n - solved))


def chance(kind, runs=1):
    """How far awl's mean of `runs` runs and Pi's single one lie apart in 95 of 100 cases if both are equally good on these tasks."""
    return 196 * math.sqrt(LUCK[kind] * (1 + 1 / runs) / PUBLISHED[kind][1])


def cells(x):
    return f"{x[0]:.1f} | {x[1]:.1f} to {x[2]:.1f}"


def score_text(rows, wanted, arm="awl", known=None, planned=None):
    """rows: measured trials of one harness. wanted: {kind: tasks of the board}. planned: {task: attempts}, by default one each.
    An attempt that is still to be run again after the server or the machine spoiled it is not a miss, and there is no score before it."""
    out, mine = [f"| | {arm}, here | 95% interval | Pi, published | 95% interval |", "|---|---:|---|---:|---|"], {}
    lines, runs = [], 1
    for kind, tasks in wanted.items():
        by = {t: [r for r in rows if r["task"] == t and not ab.is_open(r)] for t in tasks}
        ran = sum(map(bool, by.values()))
        if not ran:
            continue
        graded = sum(any(r["status"] in ab.SCORED for r in rs) for rs in by.values())
        plan = {t: max(1, (planned or {}).get(t, 1)) for t in tasks}
        if any(len(by[t]) < plan[t] for t in tasks):
            done = [r for rs in by.values() for r in rs if r["status"] in ab.SCORED]
            lines.append(f"- {TITLE[kind]}: solved {sum(r['passed'] for r in done)} of {len(done)} finished of {sum(plan.values())} planned attempts, on {len(tasks)} tasks. No score before all have run.")
            continue
        runs = min(len(rs) for rs in by.values())
        got = mine[kind] = interval(kind, [sum(r["passed"] or 0 for r in rs) / len(rs) for rs in by.values()])
        pi = published(kind)
        out.append(f"| {TITLE[kind]}, {len(tasks)} tasks | {cells(got)} | {cells(pi)} |")
        for skip, what in ((board_setup.worked_on(), "awl was not developed with"), *([] if known is None else [({*board_setup.worked_on(), *(t for t, n in known.items() if n)}, "awl had never been run on")])):
            fresh = [sum(r["passed"] or 0 for r in rs) / len(rs) for t, rs in by.items() if t not in skip]
            if not fresh:
                lines.append(f"- {TITLE[kind]}: there is no task that {what}.")
            elif len(fresh) < 10:
                lines.append(f"- {TITLE[kind]}: only {len(fresh)} tasks that {what}, {sum(fresh):g} solved. Too few for a score of their own.")
            elif len(fresh) < len(tasks):
                out.append(f"| of these, the {len(fresh)} {what} | {cells(interval(kind, fresh))} | not published | |")
        overlap = got[1] <= pi[2] and pi[1] <= got[2]
        far = abs(got[0] - pi[0]) > chance(kind, runs)
        lines.append(f"- {TITLE[kind]}: {arm} here minus Pi published {got[0] - pi[0]:+.1f} points. The intervals {'overlap' if overlap else 'do not overlap'}. "
                     f"Two equally good harnesses lie up to {chance(kind, runs):.0f} points apart by luck alone on these tasks, so this is "
                     + ("more than luck explains." if far else "too close to call."))
        if runs == 1:
            lines.append(f"- One more run here would narrow that to {chance(kind, 2):.0f} points, two more to {chance(kind, 3):.0f}. The rest is the luck of Pi's single run, which stays.")
        if graded < FLOOR[kind]:
            lines.append(f"- {TITLE[kind]}: only {graded} tasks have a verdict. The board shows no score under {FLOOR[kind]}.")
    if len(mine) == 2:
        out.append(f"| Index, the mean of both | {cells(index(mine['tb'], mine['swe']))} | {cells(index(published('tb'), published('swe')))} |")
    return "\n".join([f"## Score, {arm}", "", *(out if mine else []), "", *lines])


def effort_text(rows, kind, arm="awl"):
    done = [r for r in rows if r["status"] in ab.SCORED]
    if not done:
        return ""
    mean = lambda f: sum(map(f, done)) / len(done)
    out = [f"## Tokens and time, {arm}, {TITLE[kind]}", "", f"Means over {len(done)} tasks with a verdict: {mean(lambda r: r['tokens']):.0f} output tokens, "
           f"{mean(lambda r: r['prompt']):.0f} prompt tokens in {mean(lambda r: r['calls']):.0f} calls, {mean(lambda r: r['agent_s']) / 60:.1f} agent minutes, "
           f"of which {mean(lambda r: r['seconds']) / 60:.1f} in the model."
           + (" Pi's published row: 49553 output tokens and 28.6 agent minutes a task, with four tasks at a time on an H200." if kind == "swe" else " The board publishes neither for this benchmark."),
           "", "Slowest:", "", "| Task | Agent min | In the model, min | Output tok | Calls | Solved |", "|---|---:|---:|---:|---:|---|"]
    for r in sorted(done, key=lambda r: -r["agent_s"])[:10]:
        out.append(f"| {r['task']} | {r['agent_s'] / 60:.1f} | {r['seconds'] / 60:.1f} | {r['tokens']} | {r['calls']} | {'yes' if r['passed'] else 'no'} |")
    return "\n".join(out)


def failures_text(rows, lab, before=""):
    """The unsolved, with a column for the cause. What stands there already is kept."""
    table = [[x.strip() for x in line.strip("| ").split(" | ")] for line in before.splitlines() if line.startswith("| ")]
    old = {(c[0], c[1]): " | ".join(c[8:]) for c in table if len(c) > 8}
    out = ["# Not solved", "", "Fill in the last column; it is kept when this file is written again. Say what the harness and the model did, not what the task's answer is (PROTOCOL.md, rule 7).", "",
           "| Task | Job | Ended | Calls | Failed commands | Output tok | Agent min | Failing tests | Cause |", "|---|---|---|---:|---:|---:|---:|---:|---|"]
    for r in rows:
        if r["status"] == "pending" or r["passed"]:
            continue
        try:
            calls = records.trace(r, lab) if "window" in r else []
        except (ab.Refused, OSError):
            calls = []
        key = r["task"], r["job"]
        end = records.ending(r, calls) if r["status"] in ab.SCORED else f"no verdict: {r['reason']}"
        out.append(f"| {r['task']} | {r['job']} | {end.replace('|', '/')} | {r['calls']} | {sum(len(c['failed']) for c in calls)} | {r['tokens']} | {(r.get('agent_s') or 0) / 60:.1f} | "
                   f"{len(r['failed_tests'])} | {old.get(key) or '?'} |")
    return "\n".join(out) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("experiments", nargs="+", type=Path)
    p.add_argument("--lab", type=Path, default=Path(__file__).resolve().parents[1])
    o = p.parse_args(argv)
    lab, rows, builds, purpose, known, planned, histories, engines = o.lab.resolve(), [], {}, None, {}, {}, [], {}
    try:
        for file in o.experiments:
            exp, got = ab.measured(file, lab)
            if exp.get("setup") != board_setup.NAME:
                raise ab.Refused(f"{file} did not run under the setup {board_setup.NAME}")
            purpose = purpose or exp.get("purpose")
            for t in exp["tasks"]:  # the first of several experiments saw the least; what was not counted may have been seen
                known[t] = min(known.get(t, math.inf), exp["earlier"].get(t, 0) if "earlier" in exp else math.inf)
            for a in exp["arms"]:
                for t in exp["tasks"]:
                    planned.setdefault(a["label"], {}).setdefault(t, 0)
                    planned[a["label"]][t] += 1
            histories.append(ab.history(exp))
            for r in got:
                builds.setdefault(r["arm"], set()).add((r["sha256"], str(sorted(r["env"].items()))))
            rows += got
            pages = lab / "jobs/pages" / exp["name"]
            pages.mkdir(parents=True, exist_ok=True)
            engines[exp["name"]] = pages / "server.txt"
            file = pages / "failures.md"
            file.write_text(failures_text(got, lab, file.read_text() if file.is_file() else ""))
            for r in got:
                if r["status"] in ab.SCORED and not r["passed"] and records.logs(r, lab)[0].is_file():
                    (pages / f"{r['task']}-{r['job']}.md").write_text("\n".join([f"# {r['task']}, not solved", "", *records.story(r, records.trace(r, lab), records.guard(r, lab))]) + "\n")
            print(f"Not solved, with causes to fill in: {file.relative_to(lab)}\n")
        if any(len(b) != 1 for b in builds.values()):
            raise ab.Refused("the experiments ran different builds or settings, so they make no common score")
        for arm in builds:
            mine = [r for r in rows if r["arm"] == arm]
            kinds = {"tb": [r for r in mine if not board_setup.is_swe(r["task"])], "swe": [r for r in mine if board_setup.is_swe(r["task"])]}
            if purpose:
                print(f"## {arm}\n\n**{ab.PURPOSES[purpose]}**\n\nSolved: "
                      + (", ".join(r["task"] for r in mine if r["passed"]) or "none") + ". Not solved: " + (", ".join(r["task"] for r in mine if r["passed"] == 0) or "none")
                      + ". No verdict: " + (", ".join(r["task"] for r in mine if r["passed"] is None) or "none") + ".\n")
            else:
                print(score_text(mine, {k: board_setup.tasks(lab, k) for k, rs in kinds.items() if rs}, arm, known, planned.get(arm)) + "\n")
            for kind, rs in kinds.items():
                if rs and (text := effort_text(rs, kind, arm)):
                    print(text + "\n")
        print(server.section(engines) + "\n")
        print("\n".join(histories) + "\n\n" + ab.notes(rows))
        return 0
    except (ab.Refused, OSError, ValueError) as e:
        print(f"index: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
