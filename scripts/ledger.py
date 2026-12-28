#!/usr/bin/env python3
"""The experiment ledger: scorecard/experiments.jsonl, one line per finished experiment, append-only.

  scripts/ledger.py add EXPERIMENT.json --hypothesis TEXT
  scripts/ledger.py add --rows ROWS.json [ROWS.json ...] --name NAME --ref LABEL --hypothesis TEXT
  scripts/ledger.py show

`add` reads the same trials as `ab.py report` and applies its accept rule (ab.decide). A first success is recorded as
"confirm". `--confirms NAME` names that first line: the new trial makes the change "accepted" if it succeeds too, and it
must run the same two builds and settings on tasks the first did not use. Lines from before this rule stay as they are.
The second trial is judged at the same price. --verdict with --reason overrides the rule, only to a stricter verdict; the line
then keeps the rule's own too. To correct a line, add a new one under a new name.
"""
import argparse
import hashlib
import paired_rule
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import ab
from score import read_list

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "scorecard/experiments.jsonl"
PLATEAU = 3
STRICT = ("accepted", "confirm", "repeat", "shortlisted", "promising", "inconclusive", "rejected")  # a verdict may be overridden by one further right


def entry(name, hypothesis, rows, ref, planned, model, effort, price, confirm=(), first=None, retain=False, policy=None, prior=()):
    """One ledger line. Refuses an experiment that is still running. `first`: the line this trial is to confirm."""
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
    if policy is None:
        result = ab.legacy_decide(rows, ref, candidate, price, confirm)
        result.update(rule="retention-v1" if retain else "cost-v1", gaps=sum(r["status"] == "infra" for r in rows))
    else:
        if retain or len(rows) != planned or planned != 2 * policy["batch"]:
            raise ab.Refused("invalid paired batch")
        if any(sum(not x.get("stopped") for x in ab.attempts(r)) > policy["retries"] or r.get("retries", 0) for r in rows):
            raise ab.Refused("retry limit exceeded")
        if first and ab.deployment(rows) != first.get("deployment"):
            rows = [dict(r, verified=False) for r in rows]
        result = ab.decide(rows, ref, candidate, price, settings=policy, prior=prior, second=bool(first))
        result["policy"] = policy
    line = dict(name=name, finished=datetime.fromtimestamp(done, timezone.utc).strftime("%Y-%m-%d"), hypothesis=hypothesis,
                model=model, effort=effort, reference=arms[ref], candidate=arms[candidate],
                jobs=[rows[0]["job"], rows[-1]["job"]], price=list(price), **result)
    line["used"] = sorted({r["task"] for r in rows})  # "tasks" leaves out those whose every pair has a gap
    if first:
        without_batch = lambda p: {k: v for k, v in (p or {}).items() if k != "batch"}
        if without_batch(first.get("policy")) != without_batch(policy):
            raise ab.Refused("the two stages must use the same policy")
        if bool(first.get("retain_solves")) != retain:
            raise ab.Refused("the second trial must use the same retention rule as the first")
        same = lambda x: (x["model"], x["effort"], *(x[k][f] for k in ("reference", "candidate") for f in ("sha256", "env")))
        if same(line) != same(first):
            raise ab.Refused(f"{first['name']} compared other builds or settings, so this trial cannot confirm it")
        if list(price) != first["price"]:
            raise ab.Refused(f"{first['name']} was judged at another price, {':'.join(map(str, first['price']))}")
        if shared := {r["task"] for r in rows} & set(first.get("used", first["tasks"])):
            raise ab.Refused(f"{first['name']} already used {', '.join(sorted(shared))}; a second trial needs other tasks")
        line["confirms"] = first["name"]
    elif line["verdict"] == "accepted":
        line["verdict"] = "confirm"
    if retain:
        retention(line, planned)
    return line


def retention(line, planned):
    """Apply only stricter outcomes. Leave integrity rejections and the original rule visible."""
    line["retain_solves"] = True
    if line["verdict"] not in ("accepted", "confirm"):
        return
    if line["gaps"] or 2 * line["pairs"] != planned:
        verdict, reason = "repeat", "incomplete pairs cannot establish retention"
    elif line["lost"]:
        verdict, reason = "rejected", f"retention: {line['lost']} lost pairs, {line['won']} gained"
    else:
        return
    line.update(rule_verdict=line["verdict"], rule_reason=line["reason"], verdict=verdict, reason=reason)


def lab_commit(root=ROOT):
    """The commit of the scripts and task lists behind a verdict, "-dirty" when they differ from it. None outside git."""
    if not (root / ".git").exists():
        return None
    git = lambda *args: subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout.strip()
    return git("rev-parse", "--short=12", "HEAD") + ("-dirty" if git("status", "--porcelain", "--", "scripts", "tasks") else "")


def settled(lines):
    """Names of the first trials whose second trial has an answer."""
    return {x.get("confirms") for x in lines if x["verdict"] in ("accepted", "rejected", "inconclusive")}


def first_trial(lines, name):
    """The line that a second trial is to confirm."""
    first = next((x for x in lines if x["name"] == name), None)
    if first is None or not (first["verdict"] == "confirm" or first["verdict"] == "accepted" and "confirms" not in first):
        raise ab.Refused(f"{name} is not a first success in the ledger")
    if name in settled(lines):
        raise ab.Refused(f"{name} already had its second trial, and a verdict is final")
    return first


def read(path):
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []


def add(path, line):
    history = read(path)
    if line.get("previous") and any(x.get("previous") == line["previous"] for x in history):
        raise ab.Refused("previous look already consumed")
    if line["name"] in {x["name"] for x in history}:
        raise ab.Refused(f"{line['name']} is already in the ledger")
    with open(path, "a") as f:
        f.write(json.dumps(line) + "\n")


def show(lines):
    out = ["| Finished | Experiment | Tasks | Pairs | Solves | Gained / lost | Cost | Change | Verdict | Reason |", "|---|---|---:|---:|---:|---:|---:|---:|---|---|"]
    for x in lines:
        a, b = x["reference"]["label"], x["candidate"]["label"]
        change = f"{100 * (x['cost'][b] / x['cost'][a] - 1):+.0f}%" if x["cost"][a] else "-"
        rule = x.get("rule", "retention-v1" if x.get("retain_solves") else "cost-v1")
        out.append(f"| {x['finished']} | {x['name']} [{rule}]: {b} against {a} | {len(x['tasks'])} | {x['pairs']} | {x['solves'][a]} / {x['solves'][b]} "
                   f"| {x['won']} / {x['lost']} | {x['cost'][a]:.0f} / {x['cost'][b]:.0f} | {change} | {x['verdict']} | {x['reason']} |")
    run = 0
    for x in lines:  # "repeat" and "confirm" are no answer yet: they neither count nor reset
        run = 0 if x["verdict"] == "accepted" else run + (x["verdict"] == "rejected")
    out += ["", f"{run} rejected in a row since the last accepted change. "
            + ("Plateau: write the STATUS section before trying another lever." if run >= PLATEAU else f"Plateau at {PLATEAU}.")]
    if waiting := [x["name"] for x in lines if x["verdict"] == "confirm" and x["name"] not in settled(lines)]:
        out.insert(-1, f"Not accepted yet, waiting for a second trial on other tasks: {', '.join(waiting)}.")
    return "\n".join(out)


def accumulate(folder, history, exp, rows, hypothesis, price, first):
    """Private evidence stays with the experiment. The public ledger commits to its digest."""
    a, b = [x["label"] for x in exp["arms"]]
    if first and first.get("dataset") != exp.get("dataset"):
        raise ab.Refused("different dataset between stages")
    previous = exp.get("previous")
    prior, jobs = [], []
    if previous:
        old = next((x for x in history if x["name"] == previous), None)
        if (not old or old.get("dataset") != exp.get("dataset") or old["verdict"] != "promising" or old["hypothesis"] != hypothesis
                or old.get("confirms") != (first and first["name"]) or old["policy"] != exp["policy"]
                or old["model"] != exp["model"] or old["effort"] != exp["effort"] or old["price"] != list(price)
                or [old["reference"], old["candidate"]] != [{k: x[k] for k in ("label", "sha256", "env")} for x in exp["arms"]]):
            raise ab.Refused("previous look missing, closed or incompatible")
        if old.get("deployment") != ab.deployment(rows):
            rows = [dict(r, verified=False) for r in rows]
        raw = (folder / f"{previous}.pairs").read_bytes()
        if hashlib.sha256(raw).hexdigest() != old["evidence_sha256"]:
            raise ab.Refused("previous evidence changed")
        saved = json.loads(raw)
        if saved["schedule"] != exp["tasks"]:
            raise ab.Refused("different schedule between looks")
        prior = [paired_rule.Pair(**item) for item in saved["pairs"]]
        jobs = saved["jobs"]
    jobs.extend(r.get("planned", r["job"]) for r in rows)
    if len(jobs) != len(set(jobs)):
        raise ab.Refused("a job cannot count twice")
    line = entry(exp["name"], hypothesis, rows, a, 2*len(exp["tasks"]), exp["model"], exp["effort"], price,
                 first=first, policy=exp["policy"], prior=prior)
    if not line["deployment"]:
        rows = [dict(r, status="infra") for r in rows]
    pairs = [*prior, *ab.observations(rows, a, b, price)]
    raw = json.dumps(dict(schedule=exp["tasks"], jobs=jobs, deployment=line["deployment"],
                          previous=old["evidence_sha256"] if previous else None,
                          artifacts=[r.get("evidence_hashes") for r in rows], pairs=[vars(x) for x in pairs]), sort_keys=True).encode()
    path = folder / (exp["name"] + ".pairs")
    if path.exists() and path.read_bytes() != raw:
        raise ab.Refused("this look already has different evidence")
    temporary = path.with_suffix(".pairs.tmp")
    temporary.write_bytes(raw)
    temporary.replace(path)
    if "dataset" in exp:
        line["dataset"] = exp["dataset"]
    line.update(previous=previous, evidence_sha256=hashlib.sha256(raw).hexdigest(), experiment_sha256=ab.rules_hash(exp))
    return line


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
    p.add_argument("--retain-solves", action="store_true", help="require complete pairs and no lost solves in this trial")
    p.add_argument("--verdict", choices=("confirm", "rejected", "repeat"))
    p.add_argument("--reason")
    p.add_argument("--confirms", metavar="NAME", help="the first success that this trial repeats on other tasks")
    p.add_argument("--lab", type=Path, default=ROOT, help="harness-lab checkout with jobs/")
    p.add_argument("--file", type=Path, default=FILE)
    p.add_argument("--price", type=ab.prices, default=ab.prices("0.15:0.03:0.5"))
    o = p.parse_intermixed_args(argv)
    if o.command == "show":
        print(show(read(o.file)))
        return 0
    if bool(o.experiment) == bool(o.rows) or not o.hypothesis or (o.rows and not (o.name and o.ref)):
        p.error("add needs --hypothesis and an experiment file, or --rows with --name and --ref")
    if bool(o.verdict) != bool(o.reason):
        p.error("--verdict and --reason go together")
    try:
        exp = {}
        if o.rows:
            rows = ab.old_rows(o.rows, o.lab.resolve() / "jobs")
            name, ref, planned, model, effort = o.name, o.ref, len(rows), o.model, o.effort
        else:
            exp, rows = ab.measured(o.experiment, o.lab.resolve())
            name, ref, planned = exp["name"], o.ref or exp["arms"][0]["label"], 2 * len(exp["tasks"])
            model, effort = exp["model"], exp["effort"]
            if ab.mixed(exp["arms"]):
                raise ab.Refused("the ledger is for changes to awl, not for comparisons with another harness")
        history = read(o.file)
        first = first_trial(history, o.confirms) if o.confirms else None
        if exp.get("policy"):
            if o.retain_solves or ref != exp["arms"][0]["label"]:
                raise ab.Refused("cannot override solves-v2")
            line = accumulate(Path(o.experiment).parent, history, exp, rows, o.hypothesis, o.price, first)
        else:
            line = entry(name, o.hypothesis, rows, ref, planned, model, effort, o.price, read_list(ROOT / "tasks/confirm.txt"),
                         first, retain=o.retain_solves)
        line.update(lab=lab_commit(), versions={r["arm"]: r["version"] for r in rows if r.get("version")},
                    patches={r["arm"]: r["patch_sha256"] for r in rows if r.get("patch_sha256")})
        if o.verdict:
            if line.get("policy") and o.verdict != "rejected":
                raise ab.Refused("only an integrity rejection may override solves-v2")
            if (not line.get("policy") or o.verdict != line["verdict"]) and STRICT.index(o.verdict) <= STRICT.index(line["verdict"]):
                raise ab.Refused(f"the rule says {line['verdict']}, and a verdict can only be made stricter, not {o.verdict}")
            if o.verdict != line["verdict"]:
                line.update(rule_verdict=line["verdict"], rule_reason=line["reason"], verdict=o.verdict, reason=o.reason)
        add(o.file, line)
        print(show([line]).splitlines()[2])
        return 0
    except (ab.Refused, OSError, ValueError) as e:
        print(f"ledger: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
