#!/usr/bin/env python3
"""Watch a wide benchmark locally. No model calls, raw prompts, arguments or tool output."""
import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from collections import deque
from datetime import datetime
from pathlib import Path

from score import load_job, read_list

ROOT = Path(__file__).resolve().parents[1]
PROGRAMS = set("python python3 python3.13 pytest node npm npx cargo rustc make cmake ninja gcc g++ clang "
               "git pip pip3 uv jq rg grep sed awk find cat ls curl wget tar head tail wc go java bash sh "
               "sqlite3 ruby perl timeout zig pdflatex".split())
TOOLS = set("bash edit read write grep ls find glob search fetch todo agent apply_patch web_search".split())


def age(seconds):
    minutes, sec = divmod(max(0, int(seconds)), 60)
    return f"{minutes}m {sec:02}s" if minutes else f"{sec}s"


def summary(name, args):
    """Allow-list labels, never display filenames, commands, tool output or chat text."""
    if name not in TOOLS:
        return "tool"
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return name
    if not isinstance(args, dict):
        return name
    if name == "bash":
        commands = str(args.get("command", "")).splitlines() or [""]
        programs = []
        for part in re.split(r"&&|[;|]", commands[0]):
            for token in part.split():
                if token in ("timeout", "env", "time") or token.isnumeric():
                    continue
                program = token.rsplit("/", 1)[-1]
                if program in PROGRAMS:
                    programs.append(program)
                break
        if programs:
            return "bash   " + " / ".join(programs[:3])
    if name in {"read", "edit", "write"}:
        ext = str(args.get("path", "")).rsplit(".", 1)[-1]
        if ext in {"py", "sh", "js", "ts", "c", "cpp", "rs", "json", "md", "txt", "toml", "tex", "sql"}:
            return f"{name}   .{ext} file"
    return name


def activity(lines):
    """Pi's append-only messages and awl's tool records. Ignore partial final lines."""
    events = deque(maxlen=10)
    reply = None
    for line in lines:
        try:
            row = json.loads(line)
            if not isinstance(row, dict):
                continue
            if row.get("awl") in ("request", "tool", "end"):
                t = datetime.fromisoformat(row["t"]).timestamp() + row.get("ms", 0) / 1000
                if row["awl"] == "request":
                    reply = t
                elif row["awl"] == "tool":
                    status = "ok" if row.get("status") == "ok" else "check"
                    events.append((t, status, summary(row.get("tool"), {})))
                else:
                    events.append((t, "end", "agent session ended"))
            elif row.get("role") == "assistant" and reply:
                for call in row.get("tool_calls", []):
                    fn = call["function"]
                    events.append((reply, "call", summary(fn["name"], fn["arguments"])))
            elif row.get("type") == "message":
                msg = row["message"]
                t = datetime.fromisoformat(row["timestamp"]).timestamp()
                if msg["role"] == "assistant":
                    for part in msg.get("content", []):
                        if isinstance(part, dict) and part.get("type") == "toolCall":
                            events.append((t, "call", summary(part["name"], part.get("arguments"))))
                elif msg["role"] == "toolResult":
                    events.append((t, "error" if msg.get("isError") else "ok", summary(msg["toolName"], {})))
        except (ValueError, TypeError, KeyError, OverflowError, RecursionError, OSError):
            continue
    return list(events)


def history(trial):
    base = trial / "agent"
    paths = list(base.glob("pi/sessions/*.jsonl")) + list(base.glob("state/awl/sessions/*.jsonl"))
    if not paths:
        return []
    with max(paths, key=lambda p: p.stat().st_mtime).open("rb") as f:
        f.seek(max(0, f.seek(0, 2) - 1024 * 1024))
        return activity(f)


def query(*argv):
    try:
        return subprocess.run(argv, text=True, errors="replace", capture_output=True,
                              timeout=2).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def cpu_line(trial):
    if not re.fullmatch(r"[a-z0-9-]+__[a-zA-Z0-9]+", trial.name):
        return ""
    container = trial.name.lower() + "__env-main-1"
    out = query("docker", "top", container, "-eo", "pid,etime,time,pcpu,comm")
    rows = []
    for line in out.splitlines()[1:]:
        fields = line.split()
        if len(fields) == 5 and re.fullmatch(r"[0-9:. -]+", " ".join(fields[:4])):
            _, elapsed, cpu, pct, cmd = fields
            if re.fullmatch(r"\d+(\.\d+)?", pct):
                rows.append((float(pct), cmd if cmd in PROGRAMS else "process", elapsed, cpu))
    if not rows:
        return ""
    pct, cmd, elapsed, cpu = max(rows)
    return f"Process   {cmd}   {pct:g}% CPU avg   elapsed {elapsed}   CPU time {cpu}"


def snapshot(tag, stage, height=28):
    out = ROOT / "scorecard/filled" / f"{stage}-{tag}"
    tasks = read_list(out / "tasks.txt")
    agents = read_list(out / "agents.txt") if (out / "agents.txt").exists() else ["pi", "oppi", "goose", "awl"]
    if not set(agents) <= {"pi", "oppi", "goose", "awl"}:
        raise ValueError("unknown harness")
    status = (out / "status").read_text().splitlines()
    unit = (out / "unit").read_text().strip() if (out / "unit").exists() else f"hlab-{stage}-{tag}"
    state = query("systemctl", "--user", "is-active", "--", unit)
    if state not in ("active", "activating", "inactive", "failed"):
        state = "unknown"
    now = time.time()
    counts, detail, recent = [], [], []
    done = 0
    for agent in agents:
        path = ROOT / "jobs" / f"{stage}-glimmer-{agent}-{tag}"
        job = load_job(path, proxy_dir=path.parent / "proxy")
        calls = job.proxy_rows or []
        scores = job.task_scores()
        gaps = len(job.gaps())
        finished = len(scores) + gaps
        done += finished
        counts.append(f" {agent:<8}{finished:>3}/{len(tasks):<3}{sum(scores.values()):>6.0f}"
                      f"{len(scores)-sum(scores.values()):>7.0f}{gaps:>6}{len(calls):>9}"
                      f"{job.tokens()['completion']:>13,}")
        trials = list(path.glob("*__*/config.json"))
        for config in trials:
            trial = config.parent
            task = trial.name.split("__")[0]
            result = trial / "result.json"
            if result.exists() and task in tasks:
                label = "gap" if task not in scores else ("pass" if scores[task] else "miss")
                recent.append((result.stat().st_mtime, f"{agent} / {task}   {label}"))
        if not status or not status[-1].endswith("starting " + agent) or state in ("inactive", "failed"):
            continue
        pending = [p for p in trials if not (p.parent / "result.json").exists()]
        if not pending:
            continue
        config = max(pending, key=lambda p: p.stat().st_mtime)
        trial = config.parent
        task = trial.name.split("__")[0]
        if task not in tasks:
            continue
        start = config.stat().st_mtime
        current = [r for r in calls if r["t0"] >= start]
        detail = [f" RUNNING   {agent} / {task}   {age(now-start)}",
                  f" Trial     {len(current)} calls    {sum(r.get('completion_tokens') or 0 for r in current):,} output tokens"]
        if current:
            last = current[-1]
            detail.append(f" Reply     {age(now-last['t0']-last['model_s'])} ago   HTTP {int(last['status'])}"
                          f"   {last['model_s']:.1f}s model time")
        process = cpu_line(trial)
        if process:
            detail.append(" " + process)
        events = history(trial)
        if events:
            detail.extend(["", " RECENT TOOL EVENTS   local time"])
            for t, kind, label in events[-max(1, height-13-len(agents)):]:
                detail.append(f" {time.strftime('%H:%M:%S', time.localtime(t))}   {kind:<7}{label}")
        else:
            detail.append(" Waiting for session events")
    total = len(agents) * len(tasks)
    if done == total:
        state = "complete"
    lines = [f" HARNESS LAB    Glimmer Q4    {stage} / {tag}    {time.strftime('%H:%M:%S')}",
             f" {done}/{total} finished    {state}", "",
             " Harness    Done   Pass   Miss  Gaps    Calls   Output tok", *counts, ""]
    lines += detail or [" No active trial detected"]
    if recent:
        lines += ["", " LATEST VERDICTS"] + [" " + text for _, text in sorted(recent, reverse=True)[:3]]
    lines += ["", " Ctrl-C closes this view only. Raw commands and model text are hidden."]
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("stage", choices=("wide10", "wide20"), nargs="?", default="wide20")
    parser.add_argument("--once", action="store_true", help="print one plain-text snapshot")
    args = parser.parse_intermixed_args()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", args.tag):
        parser.error("invalid tag")
    if not (ROOT / "scorecard/filled" / f"{args.stage}-{args.tag}").is_dir():
        parser.error("batch not found")
    interactive = not args.once and sys.stdout.isatty()
    if interactive:
        print("\033[?1049h\033[?25l", end="")
    try:
        while True:
            size = shutil.get_terminal_size()
            try:
                lines = snapshot(args.tag, args.stage, size.lines)
            except (OSError, ValueError, TypeError, KeyError):
                lines = [" Waiting for complete Harbor data. Refreshing..."]
            if interactive:
                print("\033[H\033[2J", end="")
            for i, line in enumerate(lines[:size.lines-1] if interactive else lines):
                safe = re.sub(r"[^ -~]", "?", line)
                if interactive:
                    color = "1;36" if i == 0 or line.startswith(" RUNNING") else "1;33" if i == 3 else "0"
                    print(f"\033[{color}m{safe[:max(1, size.columns-1)]}\033[0m")
                else:
                    print(safe)
            if not interactive:
                break
            sys.stdout.flush()
            time.sleep(3)
    except KeyboardInterrupt:
        pass
    finally:
        if interactive:
            print("\033[?25h\033[?1049l", end="", flush=True)


if __name__ == "__main__":
    main()
