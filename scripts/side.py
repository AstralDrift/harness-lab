#!/usr/bin/env python3
"""Two runs of one task side by side, from the records alone. No model requests, and nothing of a task's tests or solution.

  scripts/side.py EXPERIMENT.json [OTHER.json] [--lab DIR]

For every task that both ran it writes LAB/jobs/pages/side/A-B/TASK.md: what each read first, every step with its result and time,
the first edit, the checks after the last edit, the prompt size of every request, tokens, the longest waits, how it ended, and the
first step that the other never took. That is a place to begin looking and not yet the cause, so the page ends with a line for a person.
"""
import argparse
import json
import re
import sys
from pathlib import Path

import ab
import hidden
import records

EDIT = re.compile(r"edit|write|patch|replace|create", re.I)
READ = re.compile(r"read|view|glob|grep|find|list|search|^ls$", re.I)
SHELL = re.compile(r"bash|shell|exec|command|terminal", re.I)
LOOKS = re.compile(r"(cat|ls|head|tail|less|find|grep|rg|sed -n|tree|file|stat|wc|pwd|which|awk)\b")
CHANGES = re.compile(r"\bsed\s+-i|\btee\b|\bpatch\b|(?<![0-9&=<>-])>>?\s*(?!/dev/|&)[\w./~$\"']|\.write\(|write_text\(")
CHECKS = re.compile(r"\b(pytest|unittest|tox|ctest|npm (run )?test|cargo (test|check)|go (test|vet)|make (test|check)|diff|cmp|assert|test_\w+|verify\w*|check\w*)\b")


def step(tool, call, shown=hidden.Guard()):
    """One tool call: what kind of step it is, what it was given in a line, and how that ended. `shown`: the trial's records.guard()."""
    try:
        given = json.loads(tool["arguments"] or "{}")
    except ValueError:
        given = {}
    given = given if isinstance(given, dict) else {}
    command = next((given[k] for k in ("command", "cmd", "script") if isinstance(given.get(k), str)), None)
    path = next((given[k] for k in ("path", "file_path", "filePath", "file", "pattern") if isinstance(given.get(k), str)), "")
    name = tool["name"] or "?"
    if command is not None and (SHELL.search(name) or not path):
        bare = re.sub(r"^\s*(cd\s+\S+\s*(&&|;)\s*)?", "", command)
        kind = "edit" if CHANGES.search(command) else "check" if CHECKS.search(command) else "read" if LOOKS.match(bare) else "run"
        text, key = " ".join(command.split()), " ".join(bare.split()[:2])
    else:
        kind = "edit" if EDIT.search(name) else "read" if READ.search(name) else "run"
        text, key = f"{name} {path}".strip(), f"{kind} {Path(path).name}"
    arguments, output = shown.step(tool["arguments"], tool["said"])
    said = [x.strip() for x in output.splitlines() if x.strip()]
    return dict(kind=kind, key=key, text=text if arguments == (tool["arguments"] or "") else arguments, failed=tool in call["failed"],
                last=said[-1] if said else "", at=call["at"] + call["end_s"])


def steps(calls, shown=hidden.Guard()):
    for c in calls:
        c["steps"] = [step(t, c, shown) for t in c["tools"]]
    return [s for c in calls for s in c["steps"]]


def cell(text, n):
    return records.brief(" ".join(text.split()), n).replace("|", "\\|").replace("`", "'")


def line(s):
    return f"{records.clock(s['at'])} `{cell(s['text'], 160)}`{', failed' if s['failed'] else ''}"


def bullets(found, none):
    return [f"- {line(s)}" for s in found] or [f"- {none}"]


def one(row, calls, done, other, name):
    edits = [i for i, s in enumerate(done) if s["kind"] == "edit"]
    checks = [s for s in done[edits[-1] + 1 if edits else 0:] if s["kind"] in ("check", "run")]
    seen = {s["key"] for s in other}
    out = [f"## {name}, {'solved' if row['passed'] else 'not solved'}", "",
           f"{records.ending(row, calls).capitalize()} after {records.clock(row['agent_s'])}: {len(calls)} requests, {len(done)} steps, {sum(s['failed'] for s in done)} failed; "
           f"{row['tokens']} output tokens, {row['prompt']} prompt tokens ({row['cached']} cached), largest prompt {row['peak_prompt']}.", "",
           "Read first:", "", *bullets([s for s in done if s["kind"] == "read"][:5], "nothing"), "",
           "First edit:", "", *bullets([done[i] for i in edits[:1]], "none"), "",
           "Checked or run after the last edit:", "", *bullets(checks[-8:], "nothing"), "",
           "First step that the other never took:", "", *bullets([s for s in done if s["key"] not in seen][:1], "none"), "",
           "Longest waits:", "", *[f"- {seconds:.0f} s at {what}" for seconds, what in records.waits(calls, 5)], ""]
    return out


def every(calls, name):
    """All steps in order. A request with several tools has one time for all of them."""
    out = [f"## {name}, every step", "", "| At | Request | Prompt tok | Reply tok | Reply s | Kind | Step | Tools s | Result | Last line it gave |", "|---|" + "---:|" * 4 + "---|---|---:|---|---|"]
    for i, c in enumerate(calls):
        head = f"| {records.clock(c['at'])} | {i + 1}{' (history rewritten)' if c['rewritten'] else ''} | {c['prompt']} | {c['out']} | {c['end_s']:.0f} "
        if not c["steps"]:
            out.append(head + f"| | (no tool) | | {c['reply'].get('finish') or ''} | |")
        for j, s in enumerate(c["steps"]):
            out.append((head if not j else "| | | | | ") + f"| {s['kind']} | `{cell(s['text'], 200)}` | {'' if j else format(c['gap'], '.0f')} | {'failed' if s['failed'] else 'ok'} | {cell(s['last'], 120)} |")
    return [*out, ""]


def page(rows, traces, names, guards=(hidden.Guard(), hidden.Guard())):
    done = [steps(t, g) for t, g in zip(traces, guards)]
    out = [f"# {rows[0]['task']}: {names[0]} and {names[1]}", "",
           "One run of each, so a difference can be luck. Kinds of step are guessed from the command. Times count from the start of the agent. "
           "A text that holds, or may hold, something from the task's tests or solution is left out.", ""]
    for i in (0, 1):
        out += one(rows[i], traces[i], done[i], done[1 - i], names[i])
    out += ["## Where they part ways", "", "The first step only one of them took is above. The cause, to be filled in by a person (what the harness did, never the task's answer):", "", "- ", ""]
    for i in (0, 1):
        out += every(traces[i], names[i])
    return "\n".join(out)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("experiments", nargs="+", type=Path)
    p.add_argument("--lab", type=Path, default=Path(__file__).resolve().parents[1])
    o = p.parse_args(argv)
    lab, runs, setups = o.lab.resolve(), {}, set()
    try:
        for file in o.experiments:
            exp, rows = ab.measured(file, lab)
            setups.add((exp.get("setup"), exp["model"], exp["effort"]))
            for r in rows:
                if r["status"] in ab.SCORED:  # the latest attempt of a task stands for its harness
                    runs.setdefault(f"{r['arm']} ({exp['name']})" if len(o.experiments) > 1 else r["arm"], {})[r["task"]] = r
        if len(setups) != 1:
            raise ab.Refused("the two ran under different setups, models or efforts, so a page beside each other would mislead")
        if len(runs) != 2:
            raise ab.Refused(f"needs the finished runs of two harnesses, found {', '.join(runs) or 'none'}")
        names = list(runs)
        out = lab / "jobs/pages/side" / "-".join(dict.fromkeys(f.stem for f in o.experiments))
        out.mkdir(parents=True, exist_ok=True)
        both = [t for t in runs[names[0]] if t in runs[names[1]]]
        for task in both:
            file, rows = out / f"{task}.md", [runs[n][task] for n in names]
            text = page(rows, [records.trace(r, lab) for r in rows], names, [records.guard(r, lab) for r in rows])
            mark = "never the task's answer):\n\n"
            if file.is_file() and (old := file.read_text().partition(mark)[2].partition("\n\n## ")[0]).strip("- \n"):
                text = text.replace(mark + "- \n", mark + old.rstrip() + "\n", 1)
            file.write_text(text)
            print(file)
        alone = sorted(set(runs[names[0]]) ^ set(runs[names[1]])) if len(o.experiments) == 1 else [t for t in runs[names[1]] if t not in both]
        print(f"{len(both)} tasks that both ran" + (f"; without a verdict from the other: {', '.join(alone)}" if alone else ""))
        return 0
    except (ab.Refused, OSError, ValueError) as e:
        print(f"side: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
