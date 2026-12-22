#!/usr/bin/env python3
"""The experiment ledger: scorecard/experiments.jsonl, one line per finished experiment, append-only.

  scripts/ledger.py add EXPERIMENT.json --hypothesis TEXT
  scripts/ledger.py add --rows ROWS.json [ROWS.json ...] --name NAME --ref LABEL --hypothesis TEXT
  scripts/ledger.py show

`add` reads the same trials as `ab.py report` and applies its accept rule (ab.decide). --verdict with --reason
overrides the rule; the line then keeps the rule's own verdict too. To correct a line, add a new one under a new name.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import ab
from score import read_list

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "scorecard/experiments.jsonl"
PLATEAU = 3


def entry(name, hypothesis, rows, ref, planned, model, effort, price, confirm=()):
    """One ledger line. Refuses an experiment that is still running."""
    waiting = [r["job"] for r in rows if r["status"] == "pending"]
    if waiting or len(rows) < planned:
        raise ab.Refused(f"not finished: {len(rows)} of {planned} trials started, {len(waiting)} without a result")
    arms = {r["arm"]: dict(label=r["arm"], sha256=r["sha256"], env=r["env"]) for r in rows}
    if len(arms) != 2 or ref not in arms:
        raise ab.Refused(f"needs two arms, one of them {ref}; found {', '.join(arms)}")
    if any(dict(label=r["arm"], sha256=r["sha256"], env=r["env"]) != arms[r["arm"]] for r in rows):
        raise ab.Refused("a label stands for more than one binary or setting")
    candidate = next(a for a in arms if a != ref)
    done = max((r["window"][1] for r in rows if "window" in r), default=None)
    if done is None:
        raise ab.Refused("no trial has a result")
    return dict(name=name, finished=datetime.fromtimestamp(done, timezone.utc).strftime("%Y-%m-%d"), hypothesis=hypothesis,
                model=model, effort=effort, reference=arms[ref], candidate=arms[candidate],
                jobs=[rows[0]["job"], rows[-1]["job"]], gaps=sum(r["status"] == "infra" for r in rows),
                price=list(price), **ab.decide(rows, ref, candidate, price, confirm))


def read(path):
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []


def add(path, line):
    if line["name"] in {x["name"] for x in read(path)}:
        raise ab.Refused(f"{line['name']} is already in the ledger")
    with open(path, "a") as f:
        f.write(json.dumps(line) + "\n")


def show(lines):
    out = ["| Finished | Experiment | Tasks | Pairs | Solves | Cost | Change | Verdict | Reason |", "|---|---|---:|---:|---:|---:|---:|---|---|"]
    for x in lines:
        a, b = x["reference"]["label"], x["candidate"]["label"]
        change = f"{100 * (x['cost'][b] / x['cost'][a] - 1):+.0f}%" if x["cost"][a] else "-"
        out.append(f"| {x['finished']} | {x['name']}: {b} against {a} | {len(x['tasks'])} | {x['pairs']} | {x['solves'][a]} / {x['solves'][b]} "
                   f"| {x['cost'][a]:.0f} / {x['cost'][b]:.0f} | {change} | {x['verdict']} | {x['reason']} |")
    run = 0
    for x in lines:  # "repeat" is no answer yet: it neither counts nor resets
        run = 0 if x["verdict"] == "accepted" else run + (x["verdict"] == "rejected")
    out += ["", f"{run} rejected in a row since the last accepted change. "
            + ("Plateau: write the STATUS section before trying another lever." if run >= PLATEAU else f"Plateau at {PLATEAU}.")]
    return "\n".join(out)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=("add", "show"))
    p.add_argument("experiment", nargs="?")
    p.add_argument("--rows", nargs="+", help="row files of the old cycle scripts")
    p.add_argument("--name", help="with --rows")
    p.add_argument("--ref", help="the reference arm (default: the experiment's first arm)")
    p.add_argument("--model", default="muse-glimmer-1.5", help="with --rows, which do not record it")
    p.add_argument("--effort", default="xhigh", help="with --rows, which do not record it")
    p.add_argument("--hypothesis")
    p.add_argument("--verdict", choices=("accepted", "rejected", "repeat"))
    p.add_argument("--reason")
    p.add_argument("--lab", type=Path, default=ROOT, help="harness-lab checkout with jobs/")
    p.add_argument("--file", type=Path, default=FILE)
    p.add_argument("--price", type=ab.prices, default=ab.prices("0.15:0.03:0.5"))
    o = p.parse_args(argv)
    if o.command == "show":
        print(show(read(o.file)))
        return 0
    if bool(o.experiment) == bool(o.rows) or not o.hypothesis or (o.rows and not (o.name and o.ref)):
        p.error("add needs --hypothesis and an experiment file, or --rows with --name and --ref")
    if bool(o.verdict) != bool(o.reason):
        p.error("--verdict and --reason go together")
    try:
        if o.rows:
            rows = ab.old_rows(o.rows, o.lab.resolve() / "jobs")
            name, ref, planned, model, effort = o.name, o.ref, len(rows), o.model, o.effort
        else:
            exp, rows = ab.measured(o.experiment, o.lab.resolve())
            name, ref, planned = exp["name"], o.ref or exp["arms"][0]["label"], 2 * len(exp["tasks"])
            model, effort = exp["model"], exp["effort"]
        line = entry(name, o.hypothesis, rows, ref, planned, model, effort, o.price, read_list(ROOT / "tasks/confirm.txt"))
        if o.verdict:
            line.update(rule_verdict=line["verdict"], rule_reason=line["reason"], verdict=o.verdict, reason=o.reason)
        add(o.file, line)
        print(show([line]).splitlines()[2])
        return 0
    except (ab.Refused, OSError, ValueError) as e:
        print(f"ledger: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
