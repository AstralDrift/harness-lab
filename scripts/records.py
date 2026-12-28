#!/usr/bin/env python3
"""The records of an ab.py experiment: is every one there, what did each trial do, and where did two harnesses part.

  scripts/records.py check EXPERIMENT.json [--lab DIR]    name every missing record (exit 1), and note each file's SHA-256
  scripts/records.py pages EXPERIMENT.json [--lab DIR]    trials.md, and a page for every task and round only one solved

Both write to LAB/jobs/pages/NAME/, which git ignores, as it does all raw records. Everything is read from what the relay
kept (scripts/record.py) and from the proxy's log, so it is the same for every harness. The grader's output is checked for and
never quoted, and a text, or the name of a tool or a file, that holds something of the task's tests/ or solution/ is left out whole (scripts/hidden.py). A page is for learning how a harness works; no task's text, answer or test may go into awl or a prompt (PROTOCOL.md, rule 7).
"""
import argparse
import json
import re
import sys
from pathlib import Path

import ab
import hidden
import record
import web_filter

SESSION = {"awl": "agent/state/awl/sessions/*.jsonl", "pi": "agent/pi/sessions/*.jsonl", "pi-board": "agent/pi/sessions/*.jsonl", "oppi": "agent/pi/sessions/*.jsonl",
           "goose": "agent/goose/xdg-data/goose/sessions/sessions.db"}
FILES = ("result.json", "config.json", "lock.json", "trial.log", "agent/trajectory.json", "verifier/reward.txt", "verifier/test-stdout.txt")
KNOWN = {part for f in (*FILES, "verifier/ctrf.json", "verifier/reward.json", "agent/awl.log", "agent/answer.md", "agent/answer.json", "agent/pi.txt") for part in f.split("/")}  # names that say nothing of a task
FAILED = re.compile(r"\[exit [1-9]\d*\]|exited with code [1-9]\d*|timed out after|Command timed out|\[timed? ?out|stop it with: kill", re.I)
CHANGE = re.compile(r"write|edit|patch|create", re.I)
DEARER = 2  # times the cost, for a page on a task both solved
CUT = 400  # characters of a command or an output on a page


def text_of(content):
    if isinstance(content, list):
        return "\n".join(p.get("text") or "" for p in content if isinstance(p, dict))
    return content if isinstance(content, str) else ""


def folder(row, lab):
    found = [p.parent for p in (lab / "jobs" / row["job"]).glob("*__*/result.json")]
    return found[0] if len(found) == 1 else None


def guard(row, lab):
    """What decides which texts of this trial a page may show."""
    trial = folder(row, lab)
    return hidden.guard(ab.task_folder(row, lab, row["task"]), trial and trial / "verifier", tuple(row.get("failed_tests") or ()))


def logs(row, lab):
    return lab / "jobs/bodies" / f"{row['job']}.jsonl", lab / "jobs/proxy" / f"{row['job']}.jsonl"


def noted(file, lab, shown):
    """The file's path for records.json. Below the trial's folder the agent and the grader choose the names, so those go through the
    trial's guard(). The grader's own are left out but for the known ones."""
    parts = file.relative_to(lab).parts
    top = 0 if parts[:2] in (("jobs", "bodies"), ("jobs", "proxy"), ("jobs", "web")) else 4 if parts[1] == "attempts" else 3
    return "/".join(parts if not top else [*parts[:top], *(p if p in KNOWN else hidden.NAME if "verifier" in parts[top:top + i] else shown.name(p) for i, p in enumerate(parts[top:]))])


def missing(row, lab):
    """What a finished trial lacks, in words."""
    trial, bodies, out = folder(row, lab), logs(row, lab)[0], []
    if trial is None:
        return ["no result.json"]
    out += [f"no {f}" for f in FILES if not (trial / f).is_file() or not (trial / f).stat().st_size]
    session = SESSION[row.get("agent", "awl")]
    if not any(p.stat().st_size for p in trial.glob(session)):
        out.append(f"no session ({session})")
    said = "agent/awl.log" if "agent" not in row else "agent/pi.txt" if row["agent"] != "goose" else None
    if said and not ((trial / said).is_file() and (trial / said).stat().st_size):
        out.append(f"no {said}")
    if not row.get("version"):
        out.append("no version in result.json")
    counted = ab.proxy_log(lab / "jobs", row["job"])
    if not counted:
        out.append("no proxy log")
    if any(c.get(k) is None for c in counted if c["status"] == 200 for k in ("t0", "model_s", "prompt_tokens", "completion_tokens")):
        out.append("a call in the proxy log without its time or tokens")
    if not bodies.is_file():
        return out + ["no requests and replies"]
    kept = record.calls(bodies)
    if len(kept) != len(counted):
        out.append(f"{len(kept)} requests kept, {len(counted)} in the proxy log")
    empty = sum(1 for c in kept if c["status"] == 200 and not c["cut"] and not any(c["reply"].values()))
    if empty:
        out.append(f"{empty} replies without content")
    asked = ab.task_folder(row, lab, row["task"]) / "instruction.md"
    squeeze = lambda s: re.sub(r"\s+", " ", s).strip()
    if asked.is_file() and not any(squeeze(asked.read_text()) in squeeze(text_of(m.get("content"))) for c in kept for m in c.get("messages", [])):
        out.append("the task's text is in no request")
    lost = row.get("retries", 0) - len([p for p in (lab / "jobs/attempts" / row["job"]).glob("*") if p.is_dir()])
    if lost > 0:
        out.append(f"{lost} thrown-away attempts without logs")
    return out


def sources(row, lab):
    """Names of a benchmark in what the trial's tools were given. The public board blocks these addresses. Here they are open, except in a run with the web filter."""
    file = logs(row, lab)[0]
    given = [t["arguments"] for c in (record.calls(file) if file.is_file() else []) for t in c["reply"].get("tool_calls") or []]
    return sorted({m.lower() for a in given for m in re.findall(r"terminal[-_ ]?bench|tbench\.ai|harbor-?framework|laude-institute|harbor-datasets|datacurve|deep-swe|swe[-_ ]?bench", a, re.I)})


def trace(row, lab):
    """The trial's calls in order: what was sent, what came back, how long each took, and what the tools said."""
    counted = sorted(ab.proxy_log(lab / "jobs", row["job"]), key=lambda c: c["t0"])
    kept = record.calls(logs(row, lab)[0])
    start, end = row["window"]
    if len(kept) != len(counted):
        raise ab.Refused(f"{row['job']}: requests and proxy log differ, see `records.py check`")
    calls = [dict(c, prompt=p["prompt_tokens"] or 0, cached=p["cached_tokens"] or 0, out=p["completion_tokens"] or 0, at=c["t0"] - start)
             for c, p in zip(kept, counted) if start <= p["t0"] <= end]
    answers = {m.get("tool_call_id"): text_of(m.get("content")) for c in calls for m in c.get("new", []) if m.get("role") == "tool"}
    finish = start + (row.get("agent_s") or 0)
    shown = guard(row, lab)
    for before, c, after in zip([{}, *calls], calls, [*calls[1:], None]):
        c["tools"] = [dict(t, name=shown.name(t["name"]) or "?", said=answers.get(t["id"], "")) for t in c["reply"].get("tool_calls") or []]
        c["failed"] = [t for t in c["tools"] if FAILED.search(t["said"][-400:])]
        c["gap"] = max(0, (after["t0"] if after else max(finish, c["t0"] + c["end_s"])) - c["t0"] - c["end_s"])
        c["rewritten"] = c is not calls[0] and "same" in c and c["same"] < len(before.get("messages", [])) - 2
    return calls


def ending(row, calls):
    if row["status"] == "timeout":
        return "stopped at the time limit"
    if not calls:
        return row.get("reason") or "no calls"
    last = calls[-1]
    if last["cut"]:
        return "last reply cut off"
    if last["status"] != 200:
        return f"last call failed with status {last['status']}"
    if row.get("exception"):
        return row["exception"]
    return {"stop": "said it was done", "length": "last reply hit its limit", "tool_calls": "ended after a tool call"}.get(
        last["reply"].get("finish"), "ended")


def clock(seconds):
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def brief(text, n=CUT):
    text = text.strip()
    return text if len(text) <= n else text[:n // 2] + f" [... {len(text) - n} characters ...] " + text[-n // 2:]


def waits(calls, n=3):
    """The longest stretches: a reply being written, or tools running until the next request."""
    all_ = [(c["end_s"], f"{clock(c['at'])} a reply of {c['out']} tokens") for c in calls]
    all_ += [(c["gap"], f"{clock(c['at'] + c['end_s'])} " + (", ".join(t["name"] for t in c["tools"]) or "no tool")) for c in calls]
    return sorted(all_, reverse=True)[:n]


def table(rows, lab, price):
    out = ["# What each trial did", "",
           "Wait is the time between a reply's end and the next request: tools and the harness itself. Longest waits count replies too. "
           "A failed command is one whose output ends with a non-zero exit code or a timeout.", "",
           "| Task | Round | Harness | Solved | Ended | Calls | Tool calls | Failed | Prompt tok | Output tok | Cost | Reply s | Wait s | Agent s | History rewritten | Longest waits |",
           "|---|---:|---|---|---|" + "---:|" * 10 + "---|"]
    for r in rows:
        try:
            calls = trace(r, lab) if "window" in r else []
        except (ab.Refused, OSError, ValueError, KeyError) as e:
            out.append(f"| {r['task']} | {r['round']} | {r['arm']} | no trace: {e if isinstance(e, ab.Refused) else type(e).__name__} |" + " |" * 12)
            continue
        solved = {1: "yes", 0: "no"}.get(r["passed"], r["status"])
        out.append(f"| {r['task']} | {r['round']} | {r['arm']} | {solved} | {ending(r, calls)} | {r['calls']} | {sum(len(c['tools']) for c in calls)} | "
                   f"{sum(len(c['failed']) for c in calls)} | {r['prompt']} | {r['tokens']} | {sum(ab.cost(r, price)):.0f} | {r['seconds']:.0f} | "
                   f"{sum(c['gap'] for c in calls):.0f} | {r.get('agent_s') or 0} | {sum(c['rewritten'] for c in calls)} | "
                   + "; ".join(f"{s:.0f} s at {what}" for s, what in waits(calls)) + " |")
    return "\n".join(out)


def moments(calls):
    """The calls worth reading, each with the reason: {index: [reason]}."""
    why = {}
    note = lambda i, text: why.setdefault(i, []).append(text)
    if calls:
        note(0, "first call")
    first = lambda test: next((i for i, c in enumerate(calls) if test(c)), None)
    for text, test in (("first change of a file", lambda c: any(CHANGE.search(t["name"]) or re.search(r"(?<!2)>\s*[\w/.]|\btee\b|sed -i", t["arguments"]) for t in c["tools"])),
                       ("first failed command", lambda c: c["failed"])):
        if (i := first(test)) is not None:
            note(i, text)
    run = 0
    for i, c in enumerate(calls):
        run = run + 1 if c["failed"] else 0
        if run == 3:
            note(i, "third failure in a row")
        if not c["failed"] and i and calls[i - 1]["failed"]:
            note(i, "works again after a failure") if sum("works again" in w for ws in why.values() for w in ws) < 5 else None
        if c["rewritten"]:
            note(i, "history rewritten before this call (a summary, or a side request)")
        if c["reply"].get("finish") == "length":
            note(i, "reply hit its limit")
        if c["cut"] or c["status"] != 200:
            note(i, f"call broken off (status {c['status']})")
    for what, key in (("longest reply", "end_s"), ("longest wait for tools", "gap")):
        for i in sorted(range(len(calls)), key=lambda i: -calls[i][key])[:2]:
            note(i, f"{what}: {calls[i][key]:.0f} s")
    for i in range(max(0, len(calls) - 3), len(calls)):
        note(i, "near the end" if i < len(calls) - 1 else "last call")
    return dict(sorted(why.items()))


def fence(text):
    ticks = "`" * max(3, 1 + max((len(m) for m in re.findall(r"`+", text)), default=0))
    return f"{ticks}text\n{text}\n{ticks}"


def story(r, calls, shown=hidden.Guard()):
    """The marked calls of one trial, in order. `shown`: the trial's guard(). Without one no text can be compared, and none is shown."""
    out = [f"## {r['arm']}, {'solved' if r['passed'] else 'not solved'}"]
    for i, why in moments(calls).items():
        c = calls[i]
        out += ["", f"### {clock(c['at'])}, call {i + 1} of {len(calls)}: {'; '.join(why)}", "",
                f"Prompt {c['prompt']} tokens, reply {c['out']} tokens in {c['end_s']:.0f} s, then {c['gap']:.0f} s until the next request."]
        for label, text in (("Thought", c["reply"].get("reasoning")), ("Said", c["reply"].get("content"))):
            if text and text.strip():
                out += ["", f"{label}:", "", fence(brief(shown.say(text)))]
        for t in c["tools"]:
            arguments, said = shown.step(t["arguments"], t["said"])
            out += ["", f"{t['name']}{', failed' if t in c['failed'] else ''}:", "", fence(brief(arguments)), "", fence(brief(said) or "(no output kept)")]
    return out


def telling(pair, price):
    """Why this pair deserves a page, or None."""
    a, b = sorted(pair, key=lambda r: -r["passed"])
    if a["passed"] != b["passed"]:
        return f"{a['arm']} solved it, {b['arm']} did not"
    if not a["passed"]:
        return "neither solved it"
    a, b = sorted(pair, key=lambda r: sum(ab.cost(r, price)))
    times = sum(ab.cost(b, price)) / max(sum(ab.cost(a, price)), 1e-9)
    return f"both solved it, {b['arm']} at {times:.1f} times the cost of {a['arm']}" if times >= DEARER else None


def page(pair, lab, price):
    """One task that tells the two harnesses apart, or that neither solved, side by side in words."""
    won, lost = sorted(pair, key=lambda r: -r["passed"])
    traces = {r["arm"]: trace(r, lab) for r in (won, lost)}
    out = [f"# {won['task']}, round {won['round']}: {telling(pair, price)}", "",
           "Picked out by rule from the recorded calls. The reasons for success or failure are for the reader to find. "
           "A text that holds, or may hold, something from the task's tests or solution is left out, and the page says where.", "",
           f"| | {won['arm']} | {lost['arm']} |", "|---|---|---|"]
    for name, f in (("Ended", lambda r, c: ending(r, c)), ("Calls", lambda r, c: r["calls"]), ("Failed commands", lambda r, c: sum(len(x["failed"]) for x in c)),
                    ("Output tokens", lambda r, c: r["tokens"]), ("Cost", lambda r, c: f"{sum(ab.cost(r, price)):.0f}"),
                    ("Reply time", lambda r, c: clock(r["seconds"])), ("Agent time", lambda r, c: clock(r.get("agent_s") or 0)),
                    ("Largest prompt", lambda r, c: r["peak_prompt"]), ("Failing tests", lambda r, c: len(r["failed_tests"]) or ("0" if r["passed"] else "?")),
                    ("Everything", lambda r, c: f"`jobs/{r['job']}/`, `jobs/bodies/{r['job']}.jsonl`")):
        out.append(f"| {name} | {f(won, traces[won['arm']])} | {f(lost, traces[lost['arm']])} |")
    for r in (won, lost):
        out += ["", *story(r, traces[r["arm"]], guard(r, lab))]
    return "\n".join(out) + "\n"


def rounds(exp, rows):
    size = len(exp["tasks"]) // exp.get("rules", {}).get("rounds", 1)
    return [dict(r, round=r["pair"] // size + 1) for r in rows]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=("check", "pages"))
    p.add_argument("experiment", type=Path)
    p.add_argument("--lab", type=Path, default=Path(__file__).resolve().parents[1], help="harness-lab checkout with jobs/")
    p.add_argument("--price", type=ab.prices, default=ab.prices("0.15:0.03:0.5"))
    o = p.parse_args(argv)
    lab = o.lab.resolve()
    try:
        exp, rows = ab.measured(o.experiment, lab)
        rows, out = [r for r in rounds(exp, rows) if r["status"] != "pending"], lab / "jobs/pages" / exp["name"]
        out.mkdir(parents=True, exist_ok=True)
        if o.command == "check":
            lacks = {r["job"]: got for r in rows if (got := missing(r, lab))}
            ran = [(x, r) for r in rows for x in (r, *ab.attempts(r))]  # the attempts that were run once more are records too
            files = {f: r for x, r in ran for d in (lab / "jobs" / x["job"], lab / "jobs/attempts" / x["job"]) for f in d.rglob("*") if f.is_file() and not f.is_symlink()}
            files.update({f: r for x, r in ran for f in logs(x, lab) if f.is_file()})
            asked = {}
            if web_filter.ruled(exp):  # one file per attempt, also of those run once more
                for x, r in ran:
                    file = lab / "jobs/web" / f"{x['job']}.jsonl"
                    asked[x["job"]] = web_filter.refused(file)
                    if asked[x["job"]] is None and x is r:  # one thrown away may have failed before its agent began
                        lacks.setdefault(r["job"], []).append(f"no record that the web filter was on in {x['job']}")
                    if file.is_file():
                        files[file] = r
            sums, same = {}, {}
            for f, r in sorted(files.items(), key=lambda x: x[0]):
                name = noted(f, lab, guard(r, lab))
                same[name] = same.get(name, 0) + 1
                name += f" {same[name]}" if same[name] > 1 else ""  # several names left out in one folder
                try:
                    sums[name] = ab.sha256(f)
                except PermissionError:
                    sums[name] = None
            (out / "records.json").write_text(json.dumps(dict(missing=lacks, sha256=sums, **(dict(refused=asked) if asked else {})), indent=1) + "\n")
            for job, got in lacks.items():
                print(f"{job}: {'; '.join(got)}")
            for r in rows:
                if got := sources(r, lab):
                    print(f"to look at, {r['job']} asked for the benchmark's own sources: {', '.join(got)}")
            for job, n in asked.items():
                if n:
                    print(f"{job}: the web filter refused {n} request{'s' * (n > 1)} (jobs/web/{job}.jsonl)")
            print(f"{len(rows)} finished trials, {len(lacks)} with something missing, {len(sums)} files noted in {out / 'records.json'}")
            return 1 if lacks else 0
        (out / "trials.md").write_text(table(rows, lab, o.price) + "\n")
        print(out / "trials.md")
        by = {}
        for r in rows:
            by.setdefault(r["pair"], []).append(r)
        order = [a["label"] for a in exp["arms"]]
        for group in by.values():
            first, *others = sorted(group, key=lambda r: order.index(r["arm"]))
            for pair in ((first, x) for x in others if first["arm"] == order[0]):
                if all(r["status"] in ab.SCORED for r in pair) and telling(pair, o.price):
                    file = out / f"{pair[0]['task']}-round{pair[0]['round']}-{pair[0]['arm']}-{pair[1]['arm']}.md"
                    file.write_text(page(pair, lab, o.price))
                    print(file)
        return 0
    except (ab.Refused, OSError, ValueError) as e:
        print(f"records: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
