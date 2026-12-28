#!/usr/bin/env python3
"""Each harness's score as the public local model board counts it, next to Pi's published row on the same model.

  scripts/index.py EXPERIMENT.json [MORE.json ...] [--lab DIR]     scripts/versus.py --setup local-llm writes the experiments

Terminal-Bench 2.1 has 88 tasks and a t interval, DeepSWE v1.0 has 113 and a Wilson interval, or a t interval with several attempts. The
index is their mean. A score is given twice: strictly, where a task that is still without a verdict after one more try is not solved, and
the board's way, which leaves it out. With several attempts a task counts with their mean.
The same is given without the tasks awl was developed with. An experiment on tasks picked by hand gets no score. Neither does a release
check, which says how many tasks of each dataset were solved, and which.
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
import web_filter

FLOOR = {"tb": 85, "swe": 110}  # tasks with a verdict that the board asks for
TITLE = {k: x.title for k, x in board_setup.DATASETS.items()}
# Pi 1.10.0 on Glimmer 1.5 UD-Q4_K_XL: the row muse15-q4 of index.json in the Space OpenEvals/local-llm-leaderboard, revision 4be7a6f4 of
# 2026-12-25. The score with its 95% interval, and that of each attempt. A task counts with its mean over the attempts that were graded.
PUBLISHED = {"tb": dict(score=(75.0, 66.8, 83.2), attempts=(74.7, 75.0)), "swe": dict(score=(67.8, 61.0, 74.7), attempts=(67.0, 69.0, 67.6))}
LOCALHOST = board_setup.read(board_setup.ROOT / "tasks/deepswe-localhost.txt")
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
    return 100 * p, 100 * max(0, p - half), 100 * min(1, p + half)


def interval(kind, scores, runs=1):
    return student(scores) if kind == "tb" or runs > 1 else wilson(sum(scores), len(scores))


def index(tb, swe):
    """The mean of the two, the distances to the bounds combined as independent errors."""
    mid = (tb[0] + swe[0]) / 2
    return mid, *(mid + s * math.hypot(tb[i] - tb[0], swe[i] - swe[0]) / 2 for i, s in ((1, -1), (2, 1)))


def published(kind):
    return PUBLISHED[kind]["score"]


def chance(kind, runs=1):
    """How far awl's mean of `runs` attempts and Pi's published mean lie apart in 95 of 100 cases if both are equally good on these tasks."""
    return 196 * math.sqrt(LUCK[kind] * (1 / len(PUBLISHED[kind]["attempts"]) + 1 / runs) / board_setup.COUNT[kind])


def cells(x):
    return f"{x[0]:.1f} | {x[1]:.1f} to {x[2]:.1f}" if x else "- | -"


def graded(rs):
    """What the board has of a task: its attempts with a verdict. A time limit without one is a miss there, and any other is left out.
    (It also grades an attempt that ended on a reply its server could not parse. Here that is spoiled, and left out: score_text() says so.)"""
    return [r["passed"] or 0 for r in rs if r["status"] in ab.SCORED or r.get("reason") == "no verifier result (AgentTimeoutError)"]


def scores(kind, by):
    """The strict score of these tasks, {task: its attempts}, and the one counted the board's way, each with its interval."""
    runs = min(map(len, by.values()))
    strict, board = [[r["passed"] or 0 for r in rs] for rs in by.values()], [got for rs in by.values() if (got := graded(rs))]
    return [interval(kind, [sum(x) / len(x) for x in way], runs) if len(way) > 1 else None for way in (strict, board)]


def score_text(rows, wanted, arm="awl", known=None, planned=None, web=False):
    """rows: measured trials of one harness. wanted: {kind: tasks of the board}. planned: {task: attempts}, by default one each.
    web: whether the run had the board's web filter too.
    An attempt that is still to be run again after the server or the machine spoiled it is not a miss, and there is no score before it."""
    out, mine = [f"| | {arm}, here | 95% interval | {arm}, counted the board's way | 95% interval | Pi, published | 95% interval |", "|---|---:|---|---:|---|---:|---|"], {}
    lines, runs = [], 1
    for kind, tasks in wanted.items():
        by = {t: [r for r in rows if r["task"] == t and not ab.is_open(r)] for t in tasks}
        ran = sum(map(bool, by.values()))
        if not ran:
            continue
        judged = sum(any(r["status"] in ab.SCORED for r in rs) for rs in by.values())
        plan = {t: max(1, (planned or {}).get(t, 1)) for t in tasks}
        if any(len(by[t]) < plan[t] for t in tasks):
            done = [r for rs in by.values() for r in rs if r["status"] in ab.SCORED]
            lines.append(f"- {TITLE[kind]}: solved {sum(r['passed'] for r in done)} of {len(done)} finished of {sum(plan.values())} planned attempts, on {len(tasks)} tasks. No score before all have run.")
            continue
        runs = min(len(rs) for rs in by.values())
        strict, board = mine[kind] = scores(kind, by)
        pi, attempts = published(kind), PUBLISHED[kind]["attempts"]
        out.append(f"| {TITLE[kind]}, {len(tasks)} tasks | {cells(strict)} | {cells(board)} | {cells(pi)} |")
        for skip, what in (*([(LOCALHOST, "not on the localhost list")] if kind == "swe" else []), (board_setup.worked_on(), "awl was not developed with"), *([] if known is None else [({*board_setup.worked_on(), *(t for t, n in known.items() if n)}, "awl had never been run on")])):
            fresh = {t: rs for t, rs in by.items() if t not in skip}
            if not fresh:
                lines.append(f"- {TITLE[kind]}: there is no task {what}.")
            elif len(fresh) < 10:
                lines.append(f"- {TITLE[kind]}: only {len(fresh)} tasks {what}, {sum(sum(r['passed'] or 0 for r in rs) / len(rs) for rs in fresh.values()):g} solved. Too few for a score of their own.")
            elif len(fresh) < len(tasks):
                out.append(f"| of these, the {len(fresh)} {what} | {' | '.join(map(cells, scores(kind, fresh)))} | not published | |")
        could = f"- {TITLE[kind]}: {arm} could use localhost inside the container and the board's Pi could not"
        if kind == "tb":
            lines.append(could + (". " if web else ", and that Pi reached the web only over HTTP and HTTPS through a filter. ") + "How many tasks that touches is not known.")
        elif touched := len(by.keys() & set(LOCALHOST)):
            lines.append(f"{could}. {touched} tasks may be touched by that (tasks/deepswe-localhost.txt), "
                         "so the score is given without them too. The board publishes no results per task, so there is no such figure for Pi.")
        got = board or strict
        apart = [x[0] - pi[0] for x in (got, strict)]
        overlap = got[1] <= pi[2] and pi[1] <= got[2]
        far = min(map(abs, apart)) > chance(kind, runs)
        lines.append(f"- {TITLE[kind]}: {arm} here minus Pi published {apart[0]:+.1f} points, both counted the board's way"
                     + (f", and {apart[1]:+.1f} by the strict score" if apart[0] != apart[1] else "") + f". The intervals {'overlap' if overlap else 'do not overlap'}. "
                     f"Pi's figure is the mean of {len(attempts)} attempts at each task ({', '.join(map(str, attempts))}), ours of {runs}. "
                     f"Two equally good harnesses lie up to {chance(kind, runs):.0f} points apart by luck alone on these tasks, so this is "
                     + ("more than luck explains." if far else "too close to call."))
        if runs == 1:
            lines.append(f"- One more run here would narrow that to {chance(kind, 2):.0f} points, two more to {chance(kind, 3):.0f}. The rest is the luck of Pi's {len(attempts)} attempts, which stays.")
        if judged < len(tasks):
            lines.append(f"- {TITLE[kind]}: {judged} of {len(tasks)} tasks have a verdict. The first score counts the others as not solved. The second leaves them out as the board does, but for a time limit, which is a miss there too. "
                         "The board also grades an attempt that ends on a reply its server cannot parse, and here that is left out, so the second score may be a little too high."
                         + (f" The board shows no score under {FLOOR[kind]}." if judged < FLOOR[kind] else ""))
    if len(mine) == 2:
        both = [index(tb, swe) if tb and swe else None for tb, swe in zip(mine["tb"], mine["swe"])]
        out.append(f"| Index, the mean of both | {' | '.join(map(cells, both))} | {cells(index(published('tb'), published('swe')))} |")
    return "\n".join([f"## Score, {arm}", "", *(out if mine else []), "", *lines])


def effort_text(rows, kind, arm="awl"):
    done = [r for r in rows if r["status"] in ab.SCORED]
    if not done:
        return ""
    mean = lambda f: sum(map(f, done)) / len(done)
    out = [f"## Tokens and time, {arm}, {TITLE[kind]}", "", f"Means over {len(done)} tasks with a verdict: {mean(lambda r: r['tokens']):.0f} output tokens, "
           f"{mean(lambda r: r['prompt']):.0f} prompt tokens in {mean(lambda r: r['calls']):.0f} calls, {mean(lambda r: r['agent_s']) / 60:.1f} agent minutes, "
           f"of which {mean(lambda r: r['seconds']) / 60:.1f} in the model."
           + (" Pi's first published attempt: 49553 output tokens and 28.6 agent minutes a task, with four tasks at a time on an H200." if kind == "swe" else " The board publishes neither for this benchmark." if kind == "tb" else ""),
           "", "Slowest:", "", "| Task | Agent min | In the model, min | Output tok | Calls | Solved |", "|---|---:|---:|---:|---:|---|"]
    for r in sorted(done, key=lambda r: -r["agent_s"])[:10]:
        out.append(f"| {r['task']} | {r['agent_s'] / 60:.1f} | {r['seconds'] / 60:.1f} | {r['tokens']} | {r['calls']} | {'yes' if r['passed'] else 'no'} |")
    return "\n".join(out)


def looked_up(row, lab):
    """Whether the agent opened a page of the benchmark or tried to: the names in what it gave its tools, and none of the text."""
    if not records.logs(row, lab)[0].is_file():
        return "not known"
    try:
        return ", ".join(records.sources(row, lab)) or "no"
    except Exception:  # as in failures_text()
        return "not known"


def check_text(rows, kind, tasks, looked, arm="awl"):
    """What a release check found on one dataset. looked: {task: looked_up()}."""
    by = {r["task"]: r for r in rows}
    got = [by.get(t) for t in tasks]
    out = [f"## {TITLE[kind]}, {arm}: {sum(bool(r and r['passed']) for r in got)} of {len(tasks)} solved", "", "| Task | Solved | Agent min | In the model, min | Output tok | Calls | Opened a page of the benchmark, or tried to |", "|---|---|---:|---:|---:|---:|---|"]
    for t, r in zip(tasks, got):
        if r is None or ab.is_open(r):
            out.append(f"| {t} | not run yet | | | | | |")
            continue
        solved = ("yes" if r["passed"] else "no" + (", its time ran out" if r["status"] == "timeout" else "")) if r["status"] in ab.SCORED else f"no verdict: {(r['reason'] or '').replace('|', '/')}"
        out.append(f"| {t} | {solved} | {(r.get('agent_s') or 0) / 60:.1f} | {r['seconds'] / 60:.1f} | {r['tokens']} | {r['calls']} | {looked.get(t, 'not known')} |")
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
        except Exception:  # whatever is wrong with one record, the others and the score stay
            calls = []
        key = r["task"], r["job"]
        end = records.ending(r, calls) if r["status"] in ab.SCORED else f"no verdict: {r['reason']}"
        out.append(f"| {r['task']} | {r['job']} | {end.replace('|', '/')} | {r['calls']} | {sum(len(c['failed']) for c in calls)} | {r['tokens']} | {(r.get('agent_s') or 0) / 60:.1f} | "
                   f"{len(r['failed_tests']) or '?'} | {old.get(key) or '?'} |")
    return "\n".join(out) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("experiments", nargs="+", type=Path)
    p.add_argument("--lab", type=Path, default=Path(__file__).resolve().parents[1])
    o = p.parse_args(argv)
    lab, rows, builds, purpose, known, planned, histories, engines, lost, web = o.lab.resolve(), [], {}, None, {}, {}, [], {}, False, True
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
            web = web and web_filter.ruled(exp) is not None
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
                    page = pages / f"{r['task']}-{r['job']}.md"
                    try:
                        page.write_text("\n".join([f"# {r['task']}, not solved", "", *records.story(r, records.trace(r, lab), records.guard(r, lab))]) + "\n")
                    except Exception as e:  # as in failures_text()
                        lost = True
                        print(f"No page for {r['task']} ({page.relative_to(lab)}): {e if isinstance(e, ab.Refused) else type(e).__name__}\n")
            print(f"Not solved, with causes to fill in: {file.relative_to(lab)}\n")
        if any(len(b) != 1 for b in builds.values()):
            raise ab.Refused("the experiments ran different builds or settings, so they make no common score")
        for arm in builds:
            mine = [r for r in rows if r["arm"] == arm]
            kinds = {k: [r for r in mine if board_setup.kind(r["task"]) == k] for k in board_setup.DATASETS}
            if purpose == "check":
                print(f"**{ab.PURPOSES[purpose]}**\n")
                for k in kinds:
                    if tasks := [t for t in planned[arm] if board_setup.kind(t) == k]:
                        print(check_text(kinds[k], k, tasks, {r["task"]: looked_up(r, lab) for r in kinds[k]}, arm) + "\n")
                print(ab.without_verdict(mine) + "\n")
                continue
            if purpose:
                print(f"## {arm}\n\n**{ab.PURPOSES[purpose]}**\n\nSolved: "
                      + (", ".join(r["task"] for r in mine if r["passed"]) or "none") + ". Not solved: " + (", ".join(r["task"] for r in mine if r["passed"] == 0) or "none")
                      + ". No verdict: " + (", ".join(r["task"] for r in mine if r["passed"] is None) or "none") + ".\n")
            else:
                print(score_text(mine, {k: board_setup.tasks(lab, k) for k, rs in kinds.items() if rs}, arm, known, planned.get(arm), web) + "\n")
            for kind, rs in kinds.items():
                if rs and (text := effort_text(rs, kind, arm)):
                    print(text + "\n")
        print(server.section(engines, purpose != "check") + "\n")
        print("\n".join(histories) + "\n\n" + ab.notes(rows))
        return int(lost)
    except (ab.Refused, OSError, ValueError) as e:
        print(f"index: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
