#!/usr/bin/env python3
"""Paired A/B experiment on two awl binaries (or two settings of one), one trial at a time. An arm may also be another
harness ("agent": "pi", "oppi" or "goose"), and then there may be more than two.

  scripts/ab.py check  EXPERIMENT.json   validate, no inference
  scripts/ab.py run    EXPERIMENT.json [--round N]   run what is missing; safe to repeat after an interruption
  scripts/ab.py report EXPERIMENT.json   paired report, also while the run is going
  scripts/ab.py report --rows ROWS.json [ROWS.json ...] --ref LABEL    old cycle scripts' rows
  scripts/ab.py report --jobs LABEL=JOB [LABEL=JOB ...] --ref LABEL    jobs with many tasks each

README.md, "Paired experiments", has the file format. State: scorecard/filled/ab-NAME.json.

Trial status: scored (a verdict), timeout (a verdict after Harbor's agent timeout; a pass only if the verifier still
passed), infra (no verdict, a non-200 or missing proxy call, wrong effort, a pass without a trajectory; left out),
pending (no trial result yet). An infra trial keeps its job number and is never rerun, except in an experiment with rules, where a
trial that the model server or the machine (a full disk too) spoiled is run once more as JOB-again (ended_by_server(), again()). An attempt during which
this script was stopped uses up no try: the next is JOB-again, then JOB-again-2 and so on, and all of them are reported. With --jobs a
non-200 call is a note, not a gap, and a timeout without a verdict is a miss, as in score.py: those harnesses may have retried the call. The first holds for every arm,
awl's too, of an experiment with another harness in it.
"""
import argparse
import paired_rule
import ast
import contextlib
import fcntl
import hashlib
import ipaddress
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import tomllib
import urllib.error
import urllib.request
from functools import lru_cache
from pathlib import Path

import server
import board_setup
from score import _ts, grader_gave_up, paired_bootstrap, read_list, verifier_never_ran

COUNTS = ("calls", "tokens", "seconds", "prompt", "cached")
IDENTITY = ("policy_sha256", "retry_limit", "arm", "task", "sha256", "env", "model", "effort", "adapter_sha256", "patch_sha256", "rules_sha256")
SCORED = ("scored", "timeout")
PURPOSES = {"causes": "For finding causes, not a score. The tasks were picked by hand, so nothing here says which harness is better.",
            "shakedown": "A shakedown, not a score. awl was developed with these tasks, so its results here say little about new ones.",
            "check": "A release check, not a score. A few tasks drawn at random, one attempt at each: it can show that something is broken, and not how good this version is."}
BUSY_LOAD, BUSY_MEMORY = 16, 2  # a machine is busy above this 1-minute load (half of its 32 CPUs) or below this much free memory in GB
BUSY = f"a 1-minute load above {BUSY_LOAD} at the start, at the end or on average (the machine has 32 CPUs, and the trial's own work counts), or less than {BUSY_MEMORY} GB of memory available at any time"
MIN_PAIRS, MIN_TASKS = 6, 5  # the least evidence decide() accepts a change on
COVERED = 0.9  # the share of planned pairs a comparison with rules needs for a verdict
DEEP_PIN = "0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea"  # v1.1, tasks/deepswe.txt
DEEP_EXCLUDED = {"helm-unified-manifest-stream", "vulture-persistent-analysis-cache", "langchain-request-coalescing",
                 "narwhals-rolling-window-suite", "skrub-duration-encoding"}
HARBOR, DATASET = "0.24.0", "d49e28f1e4ddd13d289e85a5f312a66750951932"  # as in PROTOCOL.md and light.sh
# Other harnesses: the pinned version, Harbor's arguments, and the files that make up the adapter. WINDOW is the arm's
# setting of that name, by default the served window. Harbor's own pi gets neither window nor reply limit (pi_agent.py).
PI = ["--effort", "xhigh", "--ak", "version=1.2.0", "--ak", "model_api=openai-completions", "--ak", "context_window=WINDOW", "--ak", "max_tokens=WINDOW"]
AGENTS = {"pi": ("Pi 1.2.0", ["-a", "pi_agent:Pi", *PI], ["pi_agent.py"]),
          "oppi": ("Oppi 69332e8 on Pi 1.2.0", ["-a", "oppi_agent:Oppi", *PI], ["oppi_agent.py", "pi_agent.py"]),
          "goose": ("goose v1.63.0", ["-a", "goose", "--effort", "max", "--ak", "version=v1.63.0", "--ak", "context_limit=WINDOW"], []),
          "pi-board": ("Pi 1.10.0", ["-a", "pi_agent:BoardPi", "--ak", "version=1.10.0", "--ak", "model_api=openai-completions", "--ak", "context_window=WINDOW",
                                     "--ak", f"max_tokens={board_setup.REPLY}"], ["pi_agent.py", "board_setup.py", "tb4_verifier.py"])}  # for board_setup.NAME alone
HERE = Path(__file__).resolve().parent
LOOK = 0.5  # seconds between two looks at the running trial's folder
TRIES = 2  # for every harness, when the model server or the machine spoils an attempt
WAIT_ASK, WAIT_SAY = 10, 3600  # seconds between two looks while the model slot is not to be had, and between two lines that say so
STOPPED = "this script was stopped during the attempt, which uses up no try"
ROOM, FULL = 10, 2  # GB free on the disks of jobs/ and of Docker: a try starts with at least ROOM, and a failure with less than FULL is the disk's
MAX_GAPS = 3  # consecutive infrastructure gaps before `run` stops instead of using up the schedule


class Refused(Exception):
    pass


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def source(arm):
    """What the binary was built from: SHA256-OF-THE-BINARY.patch beside it. Its first line is "commit <the base commit>",
    the rest the diff from there, if any. `git apply` skips the first line."""
    return Path(arm["binary"]).with_name(arm["sha256"] + ".patch")


# The experiment file and its schedule

def load(path, lab):
    exp = json.loads(Path(path).read_text())
    want = {"name": str, "model": str, "effort": str, "first_job": int, "tasks": list, "arms": list}
    if set(exp) - {"dataset", "rules", "setup", "purpose", "earlier", "policy", "previous", "retries"} != set(want) or any(type(exp[k]) is not t for k, t in want.items()):
        raise Refused("experiment needs exactly these fields: " + ", ".join(f"{k} ({t.__name__})" for k, t in want.items()))
    if not re.fullmatch(r"[A-Za-z0-9_-]+", exp["name"]):
        raise Refused("name may hold letters, digits, _ and -")
    if "setup" in exp and (exp["setup"], exp["effort"]) != (board_setup.NAME, board_setup.EFFORT):
        raise Refused(f"the only setup is {board_setup.NAME}, at the effort {board_setup.EFFORT}")
    if not exp["tasks"] or len(exp["arms"]) < (1 if "setup" in exp else 2):
        raise Refused("needs at least one task and two arms")
    if "dataset" in exp:
        if exp["dataset"] != "deepswe" or "setup" in exp or mixed(exp["arms"]):
            raise Refused("dataset is only for paired awl runs on DeepSWE v1.1")
        deep_names(exp["tasks"])
    if exp.get("purpose", "causes") not in PURPOSES:
        raise Refused(f"a purpose is {' or '.join(PURPOSES)}, and without one the run gives a score")
    if not isinstance(exp.get("earlier", {}), dict):
        raise Refused("earlier gives the number of awl's earlier trials for each task")
    if any((x.get("agent") == "pi-board") != ("setup" in exp) for x in exp["arms"] if "agent" in x):
        raise Refused(f"pi-board belongs to the setup {board_setup.NAME}, and is the only other harness there")
    if "policy" in exp:
        if (policy(exp["policy"]) != exp["policy"] or "rules" in exp or len(exp["arms"]) != 2
                or exp["policy"]["batch"] != len(exp["tasks"])):
            raise Refused("expected the frozen paired batch")
        try:
            paired_rule.validate_schedule(paired_rule.Plan(**exp["policy"]), exp["tasks"], second="previous" in exp)
        except ValueError as e:
            raise Refused(str(e)) from e
    if "retries" in exp and (type(exp["retries"]) is not int or not 0 <= exp["retries"] <= 5 or {"policy", "rules", "setup"} & set(exp)):
        raise Refused("retries is a small number, only where no rules set it")
    if "previous" in exp and ("policy" not in exp or not re.fullmatch(r"[a-zA-Z0-9_-]+", exp["previous"])):
        raise Refused("invalid previous batch")
    if "rules" in exp:
        n = exp["rules"].get("rounds") if isinstance(exp["rules"], dict) and set(exp["rules"]) == {"rounds", "text"} else 0
        if type(n) is not int or n < 1 or len(exp["tasks"]) % n or exp["tasks"] != exp["tasks"][:len(exp["tasks"]) // n] * n or len(set(exp["tasks"])) * n != len(exp["tasks"]):
            raise Refused("rules are rounds and text, and tasks is one list of different tasks, repeated once per round")
    if len(exp["arms"]) > 2 and not mixed(exp["arms"]):
        raise Refused("awl against awl takes exactly two arms")
    for arm in exp["arms"]:
        if "agent" in arm:
            if arm["agent"] not in AGENTS or not {"label", "agent"} <= set(arm) <= {"label", "agent", "env"}:
                raise Refused(f"another harness has label, agent ({', '.join(AGENTS)}) and optionally env")
            arm.setdefault("env", {})
            if "setup" in exp and arm["env"]:
                raise Refused(f"arm {arm['label']}: the setup {board_setup.NAME} takes no settings, each harness keeps its shipped defaults")
            if set(arm["env"]) - {"WINDOW"} or not re.fullmatch(r"[1-9]\d*", arm["env"].get("WINDOW", "1")):
                raise Refused(f"arm {arm['label']}: the only setting is WINDOW, the tokens the harness is told it has")
            continue
        if not {"label", "binary", "sha256"} <= set(arm) <= {"label", "binary", "sha256", "env"}:
            raise Refused("an arm has label, binary, sha256 and optionally env")
        arm["binary"] = str(lab / Path(arm["binary"]).expanduser())
        arm.setdefault("env", {})
        if "setup" in exp and arm["env"]:
            raise Refused(f"arm {arm['label']}: the setup {board_setup.NAME} takes no settings, each harness keeps its shipped defaults")
        if not all(isinstance(v, str) for v in arm["env"].values()):
            raise Refused(f"arm {arm['label']}: env values must be strings")
    if len({arm["label"] for arm in exp["arms"]}) != len(exp["arms"]):
        raise Refused("the arms need different labels")
    return exp


def mixed(arms):
    """Whether another harness than awl takes part."""
    return any("agent" in x for x in arms)


def rules_hash(exp):
    """What was fixed before the first trial: the whole experiment file but for the place of the binaries."""
    fixed = {**exp, "arms": [{k: v for k, v in a.items() if k != "binary"} for a in exp["arms"]]}
    return hashlib.sha256(json.dumps(fixed, sort_keys=True).encode()).hexdigest()


def adapter_of(t, repo):
    """What Harbor runs this trial through, as one hash."""
    if "agent" not in t:
        own = sha256(repo / "arena/harbor/awl_agent.py")
        return hashlib.sha256(own.encode() + b"".join((HERE / f).read_bytes() for f in ("awl_board.py", "board_setup.py", "tb4_verifier.py"))).hexdigest() if "setup" in t else own
    files = b"".join((HERE / f).read_bytes() for f in AGENTS[t["agent"]][2])
    return hashlib.sha256(json.dumps(AGENTS[t["agent"]][1]).encode() + files).hexdigest()


def plan(exp, adapter_sha):
    """Every trial in order. The first arm leads the first pair; the lead alternates within each task's repeats.
    With more arms the lead moves on by one."""
    trials, order, seen = [], list(dict.fromkeys(exp["tasks"])), {}
    patches = {a["label"]: sha256(source(a)) if "agent" not in a and source(a).is_file() else None for a in exp["arms"]}
    n, setup = len(exp["arms"]), {k: exp[k] for k in ("setup", "dataset") if k in exp}
    for i, task in enumerate(exp["tasks"]):
        lead = (order.index(task) + seen.get(task, 0)) % n
        seen[task] = seen.get(task, 0) + 1
        for j, arm in enumerate(exp["arms"][lead:] + exp["arms"][:lead]):
            slug = re.sub(r"[^A-Za-z0-9_-]+", "-", arm["label"])
            trials.append(dict(job=f"awl-verify-{exp['first_job'] + n * i + j}-{slug}", pair=i, arm=arm["label"],
                               task=task, env=arm["env"], model=exp["model"], effort=exp["effort"], patch_sha256=patches[arm["label"]],
                               **(dict(agent=arm["agent"], sha256=AGENTS[arm["agent"]][0], adapter_sha256=adapter_of(arm, None)) if "agent" in arm
                                  else dict(sha256=arm["sha256"], binary=arm["binary"], adapter_sha256=adapter_sha)), **setup,
                               **(dict(mixed=True) if mixed(exp["arms"]) else {}),
                               **(dict(policy_sha256=rules_hash(exp), retry_limit=exp["policy"]["retries"]) if "policy" in exp else {}),
                               **(dict(retry_limit=exp["retries"]) if "retries" in exp else {}),
                               **(dict(rules_sha256=rules_hash(exp)) if "rules" in exp else {})))
    return trials


# Checks

def env_problem(key, value, adapter, binary):
    """Why awl in the container would not see this setting as given, or None."""
    if not key.startswith("AWL_"):
        return "the adapter passes only AWL_* into the container"
    dropped = None
    for node in ast.walk(ast.parse(adapter)):  # the adapter's own `k not in (...)` list
        if isinstance(node, ast.Compare) and isinstance(node.ops[0], ast.NotIn):
            names = [getattr(e, "value", None) for e in getattr(node.comparators[0], "elts", [])]
            if "AWL_BIN" in names:
                dropped = names
    if dropped is None:
        return "cannot find the adapter's list of dropped AWL_* names; review env_problem()"
    if key == "AWL_TB_DEADLINE" and key in dropped:  # the adapter turns it into AWL_DEADLINE
        return None if re.fullmatch(r"on|off|\d+", value) else "must be on, off or whole seconds"
    if key in dropped or key.startswith("AWL_SANDBOX"):
        return "the adapter sets or drops it (awl's sandbox is always off in a trial)"
    if key == "AWL_REASONING":
        return "the proxy sets the effort for every request; use the experiment's effort"
    if re.search("KEY|ADVISOR|AGY|ACCOUNTS", key):
        return "a key or a second model has no place in a trial"
    if key == "AWL_SYSTEM" or (key == "AWL_PROFILE" and value not in ("auto", "off")) or (
            "/" in value and not value.startswith("/logs/")):
        return "names a file, and the adapter uploads only the binary"
    if not re.search(rb"(?<![A-Z_])" + re.escape(key).encode() + rb"(?![A-Z_])", binary):
        return "this binary does not know it"
    return None


def reach(model):
    """None when the proxy serves the model, else the problem. /v1/models costs no inference."""
    try:
        url = os.environ["HLAB_PROXY"] + "/run/ab-check/v1/models"
        with urllib.request.urlopen(url, timeout=10) as r:
            served = [m["id"] for m in json.load(r)["data"]]
        return None if served[:1] == [model] else f"endpoint serves {served}, not {model}"
    except Exception as e:  # the message could hold the address, so only the kind
        return f"model endpoint not reachable ({type(e).__name__})"


def answers(model):
    """None when the model server itself answers, else the problem. The proxy knows the answer to /v1/models without it, so this asks
    for one token. Only for a run that holds the model slot."""
    body = json.dumps(dict(model=model, messages=[dict(role="user", content="ok")], max_tokens=1)).encode()
    try:
        ask = urllib.request.Request(os.environ["HLAB_PROXY"] + "/run/ab-check/v1/chat/completions", body, {"Content-Type": "application/json", "Authorization": "Bearer local"})
        with urllib.request.urlopen(ask, timeout=60) as r:
            return None if json.load(r).get("choices") else "the model server's answer holds no reply"
    except urllib.error.HTTPError as e:
        return f"the model server does not answer (status {e.code})"
    except Exception as e:  # as in reach()
        return f"the model server does not answer ({type(e).__name__})"


def away(model):
    """Why the model server cannot be used now, or None. Waiting for it helps only as long as the proxy and the relay are there."""
    if (problem := answers(model)) and (gone := reach(model)):
        raise Refused(f"{gone}: the proxy or the relay is gone; run again to go on")
    return problem


def halt(exp, jobs, where):
    """The stop file ends a run where nothing is lost."""
    if (jobs / f"stop-{exp['name']}").exists():
        raise Refused(f"stopped {where} because of jobs/stop-{exp['name']}; remove that file and run again to go on")


def wait(problem, job, exp, jobs):
    """No attempt is started, and so none is lost, while problem() gives a reason against it. Whether there was one."""
    told = said = None
    while why := problem():
        halt(exp, jobs, f"while it waited before {job}")
        if why != said or time.monotonic() - told >= WAIT_SAY:
            told, said = time.monotonic(), why
            print(f"{time.strftime('%F %R')} waiting before {job}: {why}. jobs/stop-{exp['name']} ends the wait", flush=True)
        time.sleep(WAIT_ASK)
    return told is not None


@lru_cache(maxsize=1)
def disks(lab):
    """The folders whose disks a trial fills: jobs/, and where Docker keeps images and containers."""
    try:
        root = subprocess.run(["docker", "info", "--format", "{{.DockerRootDir}}"], capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        root = ""
    return [lab / "jobs", *([Path(root)] if root else [])]


def free(lab):
    """GB free on the fuller of these disks. One that cannot be looked at, as when Docker runs in a machine of its own, is not counted."""
    out = []
    for folder in disks(lab):
        with contextlib.suppress(OSError):
            out.append(shutil.disk_usage(folder).free / 1e9)
    return min(out, default=math.inf)


def no_room(lab):
    """Why no try may start now, or None."""
    left = free(lab)
    return f"only {left:.0f} GB free on the disk of jobs/ or of Docker, and a try needs {ROOM}" if left < ROOM else None


def deep_names(tasks):
    reserved = {t for name in ("confirm", "heldout", "vision-check", "smoke") for t in read_list(HERE.parent / f"tasks/{name}.txt")}
    if any(not isinstance(t, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", t) or t in reserved | DEEP_EXCLUDED for t in tasks):
        raise Refused("only eligible DeepSWE development tasks may be used")


def validate_deep(lab, tasks):
    """Require tracked, unmodified task definitions from the offline v1.1 checkout."""
    deep_names(tasks)
    repo = lab / "cache/deep-swe"
    if not (repo / ".git").exists():
        raise Refused("missing cache/deep-swe checkout")
    def git(*args):
        p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
        if p.returncode:
            raise Refused("could not verify cache/deep-swe")
        return p.stdout.strip()
    if git("rev-parse", "HEAD") != DEEP_PIN:
        raise Refused(f"DeepSWE needs {DEEP_PIN}")
    if git("status", "--porcelain", "--ignored=matching", "--untracked-files=all", "--", "tasks"):
        raise Refused("cache/deep-swe/tasks has local changes")
    for task in set(tasks):
        folder = repo / "tasks" / task
        meta = folder / "task.toml"
        if not meta.is_file() or meta.resolve() != meta or any(p.is_symlink() for p in folder.rglob("*")):
            raise Refused("missing or linked DeepSWE task data")
        opts = tomllib.loads(meta.read_text())
        if any(opts.get(role, {}).get("network_mode") != "no-network" for role in ("agent", "verifier")):
            raise Refused("DeepSWE requires both agent and verifier offline")


def deep_place(lab):
    """Never attach main to the gateway network. Only the sidecar can reach the proxy."""
    ip = os.environ.get("HLAB_PROXY_IP", "")
    url = os.environ.get("HLAB_PROXY", "")
    try:
        address = ipaddress.IPv4Address(ip)
    except ValueError:
        raise Refused("DeepSWE requires the proxy IPv4 address") from None
    if not address.is_private or address.is_unspecified or address.is_loopback or not re.fullmatch(rf"http://{re.escape(ip)}:[0-9]+", url):
        raise Refused("DeepSWE needs HLAB_PROXY and HLAB_PROXY_IP for the same private proxy")
    cache = lab / "cache"
    networks = re.findall(r"^    name: ([a-zA-Z0-9_.-]+)$", (cache / "gateway-net.yaml").read_text(), re.M)
    if len(networks) != 1:
        raise Refused("cannot determine the gateway network for DeepSWE")
    text = (HERE.parent / "compose/offline-net.yaml.in").read_text().replace("@NET@", networks[0])
    overlay = cache / f"climb-offline-{hashlib.sha256(text.encode()).hexdigest()[:16]}.yaml"
    if not overlay.exists():
        with overlay.open("x") as f:
            f.write(text)
    if overlay.is_symlink() or overlay.read_text() != text:
        raise Refused("offline network overlay was changed")
    return ["--cpus", "ignore", "--extra-docker-compose", str(overlay), "--allow-agent-host", ip]


def task_folder(row, lab, task):
    if row.get("dataset") == "deepswe":
        return lab / "cache/deep-swe/tasks" / task
    return board_setup.folder(lab, task) if "setup" in row else lab / "cache/terminal-bench-2-1/tasks" / task


def recording():
    """Whether HLAB_PROXY is the relay that keeps every request and reply (scripts/record.py)."""
    try:
        with urllib.request.urlopen(os.environ["HLAB_PROXY"] + "/recording", timeout=10) as r:
            return json.load(r) == {"recording": True}
    except (OSError, ValueError):
        return False


def unpinned(lab, data=True):
    """How Harbor and, if a task is from there (`data`), Terminal-Bench 2.1 differ from the pinned ones."""
    out, need, data = [], data, lab / "cache/terminal-bench-2-1"
    say = lambda *args: subprocess.run(args, capture_output=True, text=True).stdout.strip()
    if not shutil.which("harbor"):
        out.append("harbor is not on PATH")
    elif (got := say("harbor", "--version")) != HARBOR:
        out.append(f"harbor is {got or 'without a version'}, not {HARBOR}")
    if not need:
        return out
    if not (data / ".git").exists() or (got := say("git", "-C", str(data), "rev-parse", "HEAD")) != DATASET:
        out.append(f"cache/terminal-bench-2-1 is not a checkout of {DATASET[:12]}")
    elif say("git", "-C", str(data), "status", "--porcelain"):
        out.append("cache/terminal-bench-2-1 has local changes")
    return out


def adapter_problem(adapter):
    """Why the awl adapter must not run a trial: the task text on a command line. The shell that waits for awl then holds
    every word of it, so a model's `pkill -f WORD` ends the trial, and that looks like a failure of the machine."""
    run = next((f for c in ast.walk(ast.parse(adapter)) if isinstance(c, ast.ClassDef) and c.name == "Awl"
                for f in c.body if isinstance(f, ast.AsyncFunctionDef) and f.name == "run" and len(f.args.args) > 1), None)
    if run is None:
        return "the awl adapter has no Awl.run(); review adapter_problem()"
    text = {run.args.args[1].arg}
    holds = lambda node: any(isinstance(n, ast.Name) and n.id in text for n in ast.walk(node))
    steps = [n for n in ast.walk(run) if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign)) and n.value]
    for _ in steps:  # names made from the text, and names made from those
        for n in steps:
            if holds(n.value):
                text |= {t.id for target in getattr(n, "targets", None) or [n.target] for t in ast.walk(target) if isinstance(t, ast.Name)}
    for n in ast.walk(run):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr.startswith("exec") \
                and any(holds(x) for x in [*n.args, *(k.value for k in n.keywords)]):
            return "the awl adapter puts the task text on the shell's command line; take one that passes it in a file (awl's main does)"
    return None


NEWER = ". Set AWL_REPO to a newer awl checkout"


def awl_repo():
    """The awl checkout whose adapter runs awl in a trial."""
    return Path(os.environ.get("AWL_REPO") or Path.home() / "Dev/awl").resolve()


def numbers(exp):
    return range(exp["first_job"], exp["first_job"] + len(exp["tasks"]) * len(exp["arms"]))


def owner(exp):
    """Who an experiment is, wherever its file lies. Without rules its file may still grow, so there the name has to do."""
    return dict(experiment=exp["name"], rules_sha256=rules_hash(exp) if "rules" in exp or "policy" in exp else None)


def claimed(exp, lab):
    """{number: the experiment that has it}, for those of this experiment's job numbers that belong to another. The first to claim a
    number has it. An experiment that began before there were claims has the numbers of its trials and of its file in scorecard/filled."""
    mine, wanted, out = owner(exp), numbers(exp), {}
    for n in wanted:
        with contextlib.suppress(FileNotFoundError):
            has = json.loads((lab / "jobs/claims" / str(n)).read_text())
            if has != mine:
                out[n] = has["experiment"] + (" (another file of the same name)" if has["experiment"] == exp["name"] else "")
    filled = lab / "scorecard/filled"
    if (filled / f"ab-{exp['name']}.json").exists():
        return out
    for file in filled.glob("ab-*.json"):
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError, AttributeError):
            theirs = {int(m[1]) for r in json.loads(file.read_text()) if (m := re.match(r"awl-verify-(\d+)", r["job"]))}
            name = file.stem.removeprefix("ab-")
            with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
                theirs |= set(numbers(json.loads((filled / f"{name}.json").read_text()))) if theirs else set()
            out.update({n: name for n in theirs & set(wanted) if n not in out and not (lab / "jobs/claims" / str(n)).exists()})
    return out


def taken(exp, lab):
    """Why this experiment cannot have its job numbers, or None."""
    if not (got := claimed(exp, lab)):
        return None
    by = {who: sorted(n for n in got if got[n] == who) for who in got.values()}
    return "; ".join(f"job number{'s' * (len(ns) > 1)} {ns[0]}{f' to {ns[-1]}' if len(ns) > 1 else ''} belong{'s' * (len(ns) == 1)} to the experiment {who}" for who, ns in by.items()) \
        + ". Take other numbers (first_job), or free them in jobs/claims if that experiment will never run (README.md, Paired experiments)"


def claim(exp, lab):
    """Take this experiment's job numbers, all or none: one file for each, which only one can create."""
    folder, made = lab / "jobs/claims", []
    folder.mkdir(parents=True, exist_ok=True)
    whole = folder / f".{os.getpid()}"  # linked into place, so a claim is there with its owner's name or not at all
    whole.write_text(json.dumps(owner(exp)) + "\n")
    try:
        if why := taken(exp, lab):
            raise Refused(why)
        for n in numbers(exp):
            try:
                os.link(whole, folder / str(n))
                made.append(folder / str(n))
            except FileExistsError:  # ours from before, or somebody was faster
                if n in claimed(exp, lab):
                    raise Refused(taken(exp, lab)) from None
    except BaseException:
        for path in made:
            path.unlink()
        raise
    finally:
        whole.unlink()


def check(exp, trials, state, lab, adapter):
    bad = []
    for k, want in (("HLAB_PROXY", None), ("HLAB_MODEL", exp["model"]), ("HLAB_EFFORT", exp["effort"])):
        if not os.environ.get(k):
            bad.append(f"{k} is not set (export local.env first)")
        elif want and os.environ[k] != want:
            bad.append(f"{k} differs from the experiment's {want}")
    if os.environ.get("HLAB_PROXY") and (problem := reach(exp["model"])):
        bad.append(problem)
    elif "rules" in exp and os.environ.get("HLAB_PROXY") and not recording():
        bad.append("requests and replies would not be kept: take HLAB_PROXY from scripts/record-up.sh")
    deep = exp.get("dataset") == "deepswe"
    bad += unpinned(lab, not deep and ("setup" not in exp or "tb" in map(board_setup.kind, exp["tasks"])))
    if deep:
        validate_deep(lab, exp["tasks"])
        deep_place(lab)
    if problem := no_room(lab):
        bad.append(problem)
    if "setup" in exp:
        bad += board_setup.unpinned(exp["tasks"])
        if os.environ.get("HLAB_CTX") != str(board_setup.WINDOW):
            bad.append(f"HLAB_CTX is not the setup's {board_setup.WINDOW} (README.md, Against the public local model board)")
    if why := adapter_problem(adapter):
        bad.append(why + NEWER)
    if not (lab / "cache/gateway-net.yaml").is_file():
        bad.append("cache/gateway-net.yaml is missing (scripts/proxy-up.sh)")
    if mixed(exp["arms"]) and not re.fullmatch(r"[1-9]\d*", os.environ.get("HLAB_CTX", "")):
        bad.append("HLAB_CTX is not set (export local.env first)")
    for arm in exp["arms"]:
        if arm.get("agent") == "oppi" and not (HERE.parent / "cache/oppi.ts").is_file():
            bad.append("cache/oppi.ts is missing beside these scripts (scripts/light.sh oppi TAG fetches it)")
        if "agent" in arm:
            continue
        path = Path(arm["binary"])
        if not path.is_file():
            bad.append(f"{arm['label']}: no binary at {path}")
            continue
        data = path.read_bytes()
        if (got := hashlib.sha256(data).hexdigest()) != arm["sha256"]:
            bad.append(f"{arm['label']}: sha256 is {got}, expected {arm['sha256']}")
        if not state:  # an experiment that started before this rule goes on
            patch = source(arm)
            if not patch.is_file():
                bad.append(f"{arm['label']}: no source: {patch.name} must lie beside the binary (README.md, Paired experiments)")
            elif not re.match(r"commit [0-9a-f]{40}\n", patch.read_text(errors="replace")):
                bad.append(f"{arm['label']}: the first line of {patch.name} must be \"commit\" and the 40 digits of the base commit")
        for k, v in arm["env"].items():
            if why := env_problem(k, v, adapter, data):
                bad.append(f"{arm['label']}: {k} unsupported: {why}")
    for task in dict.fromkeys(exp["tasks"]):
        if not (task_folder(exp, lab, task) / "task.toml").is_file():
            bad.append(f"no task {task}")
    if why := taken(exp, lab):
        bad.append(why)
    planned = {t["job"]: t for t in trials}
    for job, row in state.items():
        if job not in planned:
            bad.append(f"{job} was run but is no longer in the plan; use a new experiment name")
        elif row.get("dataset") != planned[job].get("dataset"):
            bad.append(f"{job} used another dataset")
        elif diff := [k for k in IDENTITY if k in row and row[k] != planned[job][k]]:
            bad.append(f"{job} was run with a different {', '.join(diff)}; use a new experiment name")
    for t in trials:
        number = "-".join(t["job"].split("-")[:3])
        used = [p.name for d in ("jobs", "jobs/proxy") for p in (lab / d).glob(number + "-*")]
        if used and t["job"] not in state:
            bad.append(f"job number taken: {used[0]}")
    return bad


# Trials, read back from disk

def failed_tests(trial):
    try:
        tests = json.loads((trial / "verifier/ctrf.json").read_text())["results"]["tests"]
        return [t["name"].split("::")[-1] for t in tests if t["status"] not in ("passed", "skipped")]
    except (OSError, ValueError, KeyError):
        log = trial / "verifier/test-stdout.txt"
        text = log.read_text(errors="replace") if log.is_file() else ""
        return re.findall(r"^(?:FAILED|ERROR) \S*::(\S+)", text, re.M)


def proxy_log(jobs, job):
    log = jobs / "proxy" / (job + ".jsonl")
    return [json.loads(s) for s in log.read_text().splitlines() if s.strip()] if log.is_file() else []


def blank(status="pending", reason=None):
    return dict(status=status, reason=reason, passed=None, failed_tests=[], **dict.fromkeys(COUNTS, 0))


class Spoiled(ValueError):
    """The model server or the machine ended this trial, or kept it from being judged. It says nothing about the harness."""


def server_failed(status):
    """Whether this status is the server's or the machine's doing. The other 4xx answer a request that was wrong."""
    return not status or status >= 500 or status in (408, 429)


HEAD = re.compile(r'\{"t0": ([\d.]+), "path": "[^"]*", "status": (\d+), "first_s": [^,]+, "end_s": [\d.]+, "cut": (true|false), "error": (null|"\w+")(?:, "by": (null|"\w+"))?')


def relayed(jobs, job):
    """(start, status, broken) of every request the relay saw. It also sees those that found no proxy. Broken: the server ended the reply
    early. Records from before `by` do not say who closed a connection, so there only the kind that is always the server's counts."""
    path, out = jobs / "bodies" / f"{job}.jsonl", []
    if path.is_file():
        with open(path) as f:
            for text in f:
                if m := HEAD.match(text):
                    out.append((float(m[1]), int(m[2]), m[5] == '"server"' if m[5] else m[4] == '"IncompleteRead"'))
    return out


def ended_by_server(calls, faults, start, stopped, timed_out):
    """Why this trial says nothing about its harness, or None. The task's verdict is not looked at, and neither is the harness's exit
    code. A failed call that the harness got over does not count, and neither does one that it caused."""
    seen = sorted(faults + [(c["t0"], c["status"], False) for c in calls if not faults])
    seen = [x for x in seen if start <= x[0] <= stopped]
    if not seen:
        return "the harness sent no request"
    _, status, broken = seen[-1]
    if server_failed(status) or broken and not timed_out:
        return f"the model server failed the last request (status {status}{', reply broken off' if broken else ''}), {sum(server_failed(s) for _, s, _ in seen)} of {len(seen)} in all"
    return None


def measure(result, logged, effort=None, strict=True, faults=()):
    """One finished trial. A failed call that the harness got over is a note (`failed_calls`). Its calls are those that started between its agent's start and the trial's end:
    that includes requests an agent still made after its timeout, and leaves out attempts Harbor retried."""
    out = blank()
    try:
        try:
            data = json.loads(result.read_text())
        except ValueError:
            raise Spoiled("unreadable result.json") from None
        exc = (data.get("exception_info") or {}).get("exception_type")
        reward = ((data.get("verifier_result") or {}).get("rewards") or {}).get("reward")
        out.update(trial_task=data["task_name"].split("/")[-1], exception=exc,
                   version=(data.get("agent_info") or {}).get("version"), failed_tests=failed_tests(result.parent))
        ran = data.get("agent_execution") or {}
        if not ran.get("started_at"):
            raise Spoiled(f"the agent never started ({exc or 'no exception'})")
        start, end = _ts(ran["started_at"]), _ts(data["finished_at"])
        stopped = _ts(ran["finished_at"]) if ran.get("finished_at") else end
        out["agent_s"] = round(stopped - start)
        calls = [c for c in logged if start <= c["t0"] <= end]
        bad = [c["status"] for c in calls if c["status"] != 200]
        out.update(calls=len(calls), tokens=sum(c["completion_tokens"] or 0 for c in calls),
                   seconds=round(sum(c["model_s"] for c in calls), 2),
                   prompt=sum(c["prompt_tokens"] or 0 for c in calls), cached=sum(c["cached_tokens"] or 0 for c in calls),
                   peak_prompt=max((c["prompt_tokens"] or 0 for c in calls), default=0), window=[start, end],
                   failed_calls=len(bad), late_calls=sum(c["t0"] > stopped for c in calls),
                   estimated_calls=sum(bool(c.get("completion_estimated") or c.get("prompt_estimated")
                                            or c["cached_tokens"] is None) for c in calls))
        # One rule for every harness, whatever its exit code: did the model server end the run?
        if strict and (why := ended_by_server(calls, list(faults), start, stopped, exc == "AgentTimeoutError")):
            raise Spoiled(why)
        if not strict and len(bad) == len(calls):
            raise ValueError(f"no answered proxy call of {len(calls)}")
        if effort == board_setup.EFFORT and any({"reasoning_effort", "reasoning", "temperature", "top_p", "top_k"} & set(c["sent"]) for c in calls) or \
                effort not in (None, "", board_setup.EFFORT) and any(c["sent"].get("reasoning_effort") != effort for c in calls):
            raise ValueError("a call went out at another effort")
        if reward is None and grader_gave_up(result.parent):
            reward = 0
        if reward is None and (strict or exc != "AgentTimeoutError"):  # Harbor grades after its timeout too
            raise Spoiled(f"no verifier result ({exc or 'no exception'})")
        if reward is not None and reward < 1 and verifier_never_ran(result.parent):
            raise Spoiled("the verifier did not run")
        if (reward or 0) >= 1 and not (result.parent / "agent/trajectory.json").is_file():
            if strict:
                raise ValueError("a pass without a trajectory")  # nobody can check it for reads of the tests (PROTOCOL.md)
            out["unchecked"] = 1
        out.update(status="timeout" if exc == "AgentTimeoutError" else "scored", passed=int((reward or 0) >= 1))
    except (ValueError, KeyError, TypeError, OSError) as e:
        out.update(status="infra", reason=str(e) or type(e).__name__, spoiled=isinstance(e, Spoiled))
    return out


def retries(jobs, job):
    """How many attempts Harbor threw away and ran again."""
    try:
        return json.loads((jobs / job / "result.json").read_text())["stats"].get("n_retries", 0)
    except (OSError, ValueError, KeyError):
        return 0


def of_job(jobs, job):
    """How many trials the whole Harbor job is to have, 0 when it does not say."""
    try:
        return int(json.loads((jobs / job / "result.json").read_text()).get("n_total_trials") or 0)
    except (OSError, ValueError, AttributeError, TypeError):
        return 0


def fair(t):
    """Whether this runner alone decides about a second try (comparisons with rules), and Harbor never does."""
    return "setup" in t or "rules_sha256" in t


def refresh(row, jobs):
    """The row with its outcome from its one-trial job. Disk is the source; the stored outcome only
    serves a job folder that has been removed."""
    if not (jobs / row["job"]).exists() and row.get("status", "pending") != "pending":
        return row
    results = list((jobs / row["job"]).glob("*__*/result.json"))
    if len(results) > 1:
        return dict(row, **blank("infra", "more than one trial in the job"))
    if not results:
        return dict(row, **(dict(blank("infra", "Harbor ended without a trial result"), spoiled=True) if row.get("closed") else blank()))
    try:
        logged = proxy_log(jobs, row["job"])
    except ValueError:
        return dict(row, **blank("infra", "unreadable proxy log"), spoiled=True)
    new = dict(row, **measure(results[0], logged, row.get("effort"),
                             faults=relayed(jobs, row["job"]) if fair(row) else ()))
    new.update(unattributed_calls=len(logged) - new["calls"], retries=retries(jobs, row["job"]))
    if row.get("relay_lost"):  # what failed after that is in no record
        new.update(status="infra", reason="the relay was gone when the trial ended", passed=None, spoiled=True)
    if "disk_full" in row and not new["passed"]:
        new.update(status="infra", reason=f"the disk was full during the trial ({row['disk_full']} GB free)", passed=None, spoiled=True)
    if new.get("trial_task", row["task"]) != row["task"]:
        new.update(status="infra", reason=f"the job ran {new['trial_task']}")
    return new


# Running

def other_harbor():
    """True when any `harbor run` is alive: the older cycle scripts do not take the lock."""
    for p in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            argv = p.read_bytes().split(b"\0")
        except OSError:
            continue
        if any(a.split(b"/")[-1] == b"harbor" and b == b"run" for a, b in zip(argv, argv[1:])):
            return True
    return False


def keep_attempts(jobs, job, done):
    """Harbor deletes a failed attempt before it retries. So until done is set, link the running attempt's logs into
    jobs/attempts/JOB/1, 2 and so on. The last attempt stays in the job itself, so its links go at the end."""
    kept, seen = jobs / "attempts" / job, []
    while True:
        last = done.wait(LOOK)
        for config in (jobs / job).glob("*__*/config.json"):
            trial, files = config.parent, []
            with contextlib.suppress(OSError):  # Harbor may be deleting it right now
                at = config.stat()
                if (at.st_ino, at.st_mtime_ns) not in seen:  # written once, when an attempt starts
                    seen.append((at.st_ino, at.st_mtime_ns))
                files = [*trial.iterdir(), *(Path(d, f) for d, _, names in os.walk(trial / "agent") for f in names)]
            for path in files:
                copy = kept / str(len(seen)) / path.relative_to(trial)
                with contextlib.suppress(OSError):  # as above, or a file only the container's root may read
                    if path.is_symlink() or not path.is_file() or copy.exists() and copy.samefile(path):
                        continue
                    copy.parent.mkdir(parents=True, exist_ok=True)
                    copy.unlink(missing_ok=True)
                    os.link(path, copy)  # a link also gets what is written later, up to the end
        if last:
            break
    if seen and any((jobs / job).glob("*__*/result.json")):
        shutil.rmtree(kept / str(len(seen)), ignore_errors=True)
        with contextlib.suppress(OSError):
            kept.rmdir()  # only when empty


def launch(t, lab, repo, lock):
    url = os.environ["HLAB_PROXY"] + "/run/" + t["job"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("AWL_")}
    env.update({"AWL_MAX_TOKENS": "0", **t["env"]})
    env.update(AWL_BIN=t.get("binary", ""), PYTHONPATH=str(repo), AWL_TB_URL=url, AWL_TB_MODEL=t["model"],
               AWL_REASONING=t["effort"], OPENAI_BASE_URL=url + "/v1", OPENAI_API_BASE=url + "/v1")
    agent = ["-a", "arena.harbor.awl_agent:Awl"]
    place = ["--cpus", "ignore", "--extra-docker-compose", str(lab / "cache/gateway-net.yaml")]
    if t.get("dataset") == "deepswe":
        place = deep_place(lab)
    if "setup" in t:  # `off` sends no effort
        place = board_setup.harbor_args(lab, t["task"], os.environ["HLAB_PROXY_IP"])
        env.update({"AWL_MAX_TOKENS": str(board_setup.REPLY), **t["env"]}, AWL_REASONING="off", PYTHONPATH=f"{HERE}:{repo}")
        agent = ["-a", "awl_board:Awl"]
    if "agent" in t:
        env = {k: v for k, v in env.items() if not k.startswith("AWL_")}
        env["PYTHONPATH"] = str(HERE)
        window = t["env"].get("WINDOW") or os.environ["HLAB_CTX"]
        agent = ["-m", "openai/" + t["model"], *(x.replace("WINDOW", window) for x in AGENTS[t["agent"]][1])]
    if "setup" in t:
        env["HLAB_HISTORY"] = board_setup.history(lab, t["task"])
    cmd = ["harbor", "run", "--yes", "--job-name", t["job"], "--jobs-dir", str(lab / "jobs"),
           "-p", str(task_folder(t, lab, t["task"]).parent), "-n", "1", "-k", "1", "-r", "0" if fair(t) or "retry_limit" in t else "2", "-e", "docker",
           *place, *agent, "-i", t["task"]]
    # Harbor inherits the lock, so the slot stays taken if only this script dies.
    done = threading.Event()
    keeper = threading.Thread(target=keep_attempts, args=(lab / "jobs", t["job"], done), daemon=True)
    keeper.start()
    try:
        return subprocess.run(cmd, cwd=lab, env=env, pass_fds=(lock.fileno(),)).returncode
    finally:
        done.set()
        keeper.join()


def serving_id(model, effort):
    """A local deployment, not just an alias. Never persist container arguments, paths or credentials."""
    if (os.getenv("HLAB_MODEL"), os.getenv("HLAB_EFFORT"), os.getenv("HLAB_CTX")) != (model, effort, "262144"):
        return None

    def inspect(name):
        fmt = '{{.Id}} {{.State.StartedAt}} {{.State.Running}} {{range .NetworkSettings.Networks}}{{.IPAddress}},{{end}} {{json .Args}}'
        raw = subprocess.check_output(["docker", "inspect", name, "--format", fmt], timeout=8, stderr=subprocess.DEVNULL, text=True)
        ident, started, running, ips, args = raw.strip().split(" ", 4)
        if running != "true" or not re.fullmatch("[0-9a-f]{64}", ident):
            raise ValueError
        return [ident, started], ips.split(","), json.loads(args)

    try:
        name = os.getenv("HLAB_PROXY_NAME", "hlab-proxy")
        proxy, ips, args = inspect(name)
        flag = lambda key: args[args.index(key) + 1]
        if [flag(x) for x in ("--model", "--reasoning", "--ctx")] != [model, effort, "262144"]:
            return None
        gateway = re.fullmatch(r"http://([\w.-]+-gateway):[0-9]+", flag("--upstream"))
        if not gateway:
            return None
        port = flag("--port")
        relay = None
        if os.environ["HLAB_PROXY"] not in [f"http://{ip}:{port}" for ip in ips if ip]:
            relay, ips, relay_args = inspect(name + "-record")
            if (os.environ["HLAB_PROXY"] not in [f"http://{ip}:{port}" for ip in ips if ip]
                    or relay_args[relay_args.index("--to") + 1] != f"http://{name}:{port}"):
                return None
        gate, _, _ = inspect(gateway[1])
        engine, _, argv = inspect(gateway[1].removesuffix("-gateway") + "-engine")
        options = server.parse(" ".join(argv))
        if (not re.fullmatch(server.FILE, options.get("model", ""))
                or options.get("context") != "262144" or options.get("slots", "1") != "1"
                or any(options.get(k) != "f16" for k in ("keys", "values"))):
            return None
        # Container IDs bind immutable launch arguments, image and mounts; StartedAt distinguishes restarts.
        return hashlib.sha256(json.dumps([engine, gate, proxy, relay, model, effort, options]).encode()).hexdigest()
    except (ValueError, TypeError, KeyError, IndexError, OSError, subprocess.SubprocessError):
        return None


def evidence_hashes(trial, proxy):
    return [sha256(p) for p in (trial / "agent/trajectory.json", trial / "result.json", proxy)]


def stamp(row, jobs, started):
    """Only the launcher can associate a completed trajectory with both the binary and the deployment."""
    if not started or row["status"] not in SCORED or started != serving_id(row["model"], row["effort"]):
        return
    try:
        sampling = {"temperature", "top_p", "top_k", "min_p", "seed", "repeat_penalty", "presence_penalty", "frequency_penalty"}
        if any(sampling.intersection(call["sent"]) for call in proxy_log(jobs, row["job"])):
            return  # request overrides cannot be attributed to engine defaults
        trial, = (jobs / row["job"]).glob("*__*/result.json")
        row["evidence_hashes"] = evidence_hashes(trial.parent, jobs / "proxy" / (row["job"] + ".jsonl"))
        row["serving_id"] = started
    except (OSError, ValueError, TypeError, KeyError):
        pass  # no complete evidence; scoring is independent


def read_state(path):
    return {r.get("planned", r["job"]): r for r in json.loads(path.read_text())} if path.exists() else {}


def save(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(list(state.values()), indent=1) + "\n")
    os.replace(tmp, path)


class Machine:
    """The machine's load and its free disk space while a trial runs, looked at every second."""

    def __init__(self, lab):
        self.lab = lab

    def __enter__(self):
        self.loads, self.free, self.room, self.done = [], [], [], threading.Event()
        self.thread = threading.Thread(target=self.watch, daemon=True)
        self.look()
        self.thread.start()
        return self

    def look(self):
        self.loads.append(os.getloadavg()[0])
        self.free.append(int(re.search(r"MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text())[1]) / 1e6)
        self.room.append(free(self.lab))

    def watch(self):
        while not self.done.wait(1):
            self.look()

    def __exit__(self, *_):
        self.done.set()
        self.thread.join()
        self.look()

    def told(self):
        return dict(start=round(self.loads[0], 1), end=round(self.loads[-1], 1), mean=round(mean(self.loads), 1), peak=round(max(self.loads), 1), least_free_gb=round(min(self.free), 1))


def full(room):
    """What a trial's row says of the disk: nothing, unless it ran full."""
    return dict(disk_full=round(room, 1)) if room < FULL else {}


def busy(load):
    return max(load["start"], load["end"], load["mean"]) > BUSY_LOAD or load["least_free_gb"] < BUSY_MEMORY


def thrown_away(row, jobs):
    """What a discarded attempt was and what it used. Its folder and logs stay where they are."""
    try:
        calls = proxy_log(jobs, row["job"])
    except ValueError:
        calls = []
    total = lambda k: sum(c[k] or 0 for c in calls)
    return dict(job=row["job"], reason=STOPPED if row.get("stopped") else row["reason"], **(dict(stopped=True) if row.get("stopped") else {}), calls=len(calls), prompt=total("prompt_tokens"), cached=total("cached_tokens"), tokens=total("completion_tokens"), load=row.get("load"))


def clear_leftovers(jobs):
    """Remove the containers that a hard kill left of any trial in jobs/, also another experiment's: they would go on asking the model.
    Only for a run that holds the model slot while no Harbor runs."""
    ids = subprocess.run(["docker", "ps", "-q"], capture_output=True, text=True).stdout.split()
    if not ids:
        return
    said = subprocess.run(["docker", "inspect", *ids, "--format", '{{.Id}} {{index .Config.Labels "com.docker.compose.project"}} {{range .Mounts}}{{.Source}} {{end}}'], capture_output=True, text=True).stdout
    lines, left = [x.split(" ") for x in said.splitlines()], {}
    for one, project, *mounts in lines:
        for m in mounts:
            if m.startswith(f"{jobs}/awl-verify-"):
                left[project or one] = m.removeprefix(f"{jobs}/").split("/")[0]
    for one, project, *_ in lines:
        if job := left.get(project or one):
            print(f"left by a trial that was killed, removed: container {one[:12]} of {job}", flush=True)
            subprocess.run(["docker", "rm", "-f", one], capture_output=True)


def attempts(row):
    """The attempts at this trial that were thrown away, in order."""
    return [row["first"], *row.get("more", [])] if "first" in row else []


def again(t, row):
    """A trial that the model server or the machine spoiled is run once more, for every harness alike, and the last one counts.
    A gap that the harness made itself (its own effort in a request, a pass that left no trajectory) stays one."""
    if "retry_limit" in t:
        return row["status"] == "infra" and row.get("spoiled", False) and sum(not x.get("stopped") for x in [*attempts(row), row]) <= t["retry_limit"]
    return fair(t) and row["status"] == "infra" and row.get("spoiled", False) and sum(not x.get("stopped") for x in [*attempts(row), row]) < TRIES


def is_open(row):
    """Whether this trial has still to run or to end."""
    return row["status"] == "pending" or again(row, row)


def cut_short(row, jobs):
    """Whether an attempt that this script did not see the end of came to none: it left no result, half of one, one without a verdict
    (Harbor names the first exception, so a stop during the grading may read as the agent's timeout), or one that says it was cancelled."""
    return (fair(row) or "retry_limit" in row) and row["status"] == "infra" and row.get("spoiled", False) and (
        row.get("exception") in ("CancelledError", "KeyboardInterrupt") or row["reason"] == "unreadable result.json"
        or row["reason"].startswith("no verifier result") or not any((jobs / row["job"]).glob("*__*/result.json")))


def next_attempt(t, row, jobs):
    """What to launch now, given the row of the attempt before, if any."""
    if row is None:
        return dict(t)
    if not row.get("closed"):  # written down, and nothing of it ever started
        return dict(t, **{k: row[k] for k in ("job", "planned", "first", "more") if k in row})
    first, *more = [*attempts(row), thrown_away(row, jobs)]
    return dict(t, job=t["job"] + "-again" + (f"-{len(more) + 1}" if more else ""), planned=t["job"], first=first, **(dict(more=more) if more else {}))


def stop_after():
    """STOP_AFTER: the number of finished tasks after which a run ends, as if the stop file had been laid while the last of them ran."""
    text = os.environ.get("STOP_AFTER") or None
    if text and not re.fullmatch(r"[1-9]\d*", text):
        raise Refused("STOP_AFTER is a number of tasks, 1 or more")
    return int(text) if text else math.inf


def run(exp, trials, state_path, lab, repo, only=None, *, guard=None):
    """`only`: the pairs to run now, by default all."""
    jobs, gaps, before, ended, most = lab / "jobs", 0, None, 0, stop_after()
    adapter = repo / "arena/harbor/awl_agent.py"
    with open(jobs / "wide10.lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused("another batch owns the model slot (jobs/wide10.lock)") from None
        state = read_state(state_path)  # under the lock, so no other run is writing it
        claim(exp, lab)
        if not other_harbor():
            clear_leftovers(jobs)
        for t in trials:
            job = t["job"]
            if only is not None and t["pair"] not in only:
                if t["pair"] < only[0] and not state.get(job, {}).get("closed"):
                    raise Refused(f"{job} of an earlier round has not run")
                continue
            if t["pair"] != before:
                halt(exp, jobs, "between two tasks")
                ended += before is not None  # tasks that an earlier start of this run finished count too
                if ended >= most:
                    raise Refused(f"stopped between two tasks because of STOP_AFTER: {ended} are finished; run again without it to go on")
            before = t["pair"]
            row = state.get(job)
            if row and (row.get("closed") or (jobs / row["job"]).exists() or (jobs / "proxy" / (row["job"] + ".jsonl")).exists()):
                seen = row.get("closed")
                row = refresh(dict(row, closed=True, **({} if seen else full(free(lab)))), jobs)
                if not seen and (guard or fair(row)) and cut_short(row, jobs):  # elsewhere a registered limit on tries counts every one
                    row.update(stopped=True, reason=STOPPED)
                if guard and row["status"] in SCORED and "evidence_hashes" not in row:
                    # This script was killed while the trial ran, so nobody saw which model server it ended on. It uses up no try.
                    row.update(blank("infra", "the lab was killed during the trial"), spoiled=True, stopped=True)
                state[job] = row
                save(state_path, state)
                print("have", row["job"], row["status"], flush=True)
                if not again(t, state[job]):
                    if guard and guard(job, row):
                        return
                    continue
            if bad := check(exp, trials, state, lab, adapter.read_text()):
                raise Refused("\n".join(bad))
            if adapter_of(t, repo) != t["adapter_sha256"]:
                raise Refused(f"the {t.get('agent', 'awl')} adapter changed during the run")
            row = state.get(job)
            while row is None or not row.get("closed") or again(t, row):
                one = next_attempt(t, row, jobs)
                if one["job"] != job:
                    halt(exp, jobs, f"before {one['job']}")
                    if problem := reach(exp["model"]) or no_room(lab):
                        raise Refused(f"{problem}; run again to give {job} its next try")
                if wait(lambda: "another harbor run is using the model slot" if other_harbor() else away(exp["model"]) if fair(t) else None, one["job"], exp, jobs):
                    clear_leftovers(jobs)
                    if problem := no_room(lab):  # it was looked at before the wait, which may have taken days
                        raise Refused(f"{problem}; run again to go on")
                state[job] = one
                kept = jobs / ".room"  # given up after the try, so that a full disk still takes the line that says so
                kept.write_bytes(os.urandom(1_000_000))
                save(state_path, state)
                print("start", one["job"], t["task"], flush=True)
                started = None if "agent" in one or "setup" in one else serving_id(one["model"], one["effort"])
                with Machine(lab) as machine:
                    code = launch(one, lab, repo, lock)
                kept.unlink(missing_ok=True)
                if "rules_sha256" in one and not recording():
                    one["relay_lost"] = True
                row = state[job] = refresh(dict(one, closed=True, harbor_exit=code, load=machine.told(), **full(min(machine.room))), jobs)
                stamp(row, jobs, started)
                save(state_path, state)
                print(json.dumps(dict(row, failed_tests=len(row["failed_tests"]))), flush=True)  # their names stay in the state file
            if guard and guard(job, row):
                return
            gaps = gaps + 1 if row["status"] == "infra" else 0
            if gaps == MAX_GAPS:
                raise Refused(f"{MAX_GAPS} infrastructure gaps in a row; fix the setup, then run again to go on")


# Reporting

def old_rows(paths, jobs):
    """Rows of the one-off cycle scripts, measured again from disk: two consecutive rows are a pair."""
    rows, pair = [], 0
    for path in paths:
        got = json.loads(Path(path).read_text())
        rows += [dict(job=r["job"], arm=r["arm"], task=r["task"], sha256=r["sha"], env={}, closed=True,
                      pair=pair + i // 2) for i, r in enumerate(got)]
        pair += (len(got) + 1) // 2
    if len({r["job"] for r in rows}) != len(rows):
        raise Refused("the same job appears twice")
    return [refresh(r, jobs) for r in rows]


def artifact_ok(row, jobs):
    try:
        result, = (jobs / row["job"]).glob("*__*/result.json")
        return row.get("evidence_hashes") == evidence_hashes(result.parent, jobs / "proxy" / (row["job"] + ".jsonl"))
    except (OSError, ValueError):
        return False


def scheduled_attempt(row, job):
    """Bind the measured job and its discarded predecessors to one scheduled slot."""
    prior = attempts(row)
    if not prior:
        return row.get("job") == job and "planned" not in row and "more" not in row
    expected = [job, job + "-again", *(f"{job}-again-{i}" for i in range(2, len(prior) + 1))]
    return (row.get("planned") == job and all(isinstance(r, dict) for r in prior)
            and [r.get("job") for r in [*prior, row]] == expected)


def checked_rows(exp, state, lab, adapter):
    """Recheck private artifacts. Never trust a saved verification flag."""
    expected = {t["job"]: t for t in plan(exp, adapter)}
    binaries = {a["label"]: sha256(a["binary"]) if Path(a["binary"]).is_file() else None for a in exp["arms"]}
    for job, saved in state.items():
        row = refresh(saved, lab / "jobs")
        t = expected.get(job)
        valid = (t and scheduled_attempt(row, job) and row.get("closed") and row.get("trial_task") == t["task"]
                 and binaries[t["arm"]] == t["sha256"] and t["patch_sha256"]
                 and all(row.get(k) == t.get(k) for k in (*IDENTITY, "pair", "dataset"))
                 and artifact_ok(row, lab / "jobs"))
        yield dict(row, verified=bool(valid))


def deployment(rows):
    """A deployment and adapter are comparable only within a verified batch."""
    identities = {(r.get("serving_id"), r.get("adapter_sha256")) for r in rows if r["status"] in SCORED}
    if len(identities) != 1 or any(r.get("verified") is not True for r in rows if r["status"] in SCORED):
        return None
    identity = identities.pop()
    if all(isinstance(x, str) and re.fullmatch("[0-9a-f]{64}", x) for x in identity):
        return list(identity)


def measured(path, lab):
    """An experiment file and its trials so far, read again from disk."""
    exp = load(path, lab)
    state = read_state(lab / "scorecard/filled" / f"ab-{exp['name']}.json")
    if not state:
        raise Refused("no trials yet")
    pin = rules_hash(exp) if "policy" in exp else None
    if any(r.get("policy_sha256") != pin for r in state.values()):
        raise Refused("registered policy or schedule changed")
    want = rules_hash(exp) if "rules" in exp else None  # a file that lost its rules is another file too
    if other := sorted(r["job"] for r in state.values() if r.get("rules_sha256") != want):
        raise Refused(f"{Path(path).name} is not the file that {len(other)} trials ran under ({other[0]} first): its rules, tasks, arms or settings have changed since")
    if any(row.get("dataset") != exp.get("dataset") for row in state.values()):
        raise Refused("the dataset changed after the trial")
    if pin:
        adapter = Path(path).parent.parent.parent / "adapter/arena/harbor/awl_agent.py"
        if Path(path).parent.name == "confirm":
            adapter = Path(path).parent.parent / "adapter/arena/harbor/awl_agent.py"
        if not adapter.is_file():
            adapter = awl_repo() / "arena/harbor/awl_agent.py"
        checked = list(checked_rows(exp, state, lab, sha256(adapter) if adapter.is_file() else None))
        return exp, checked
    return exp, [refresh(r, lab / "jobs") for r in state.values()]


def job_rows(specs, jobs):
    """One row per trial of whole Harbor jobs (LABEL=JOB, any harness). The n-th attempts at a task pair up."""
    rows = []
    for spec in specs:
        label, _, job = spec.rpartition("=")
        if not (jobs / job).is_dir():
            raise Refused(f"no job {job}")
        logged, mine = proxy_log(jobs, job), []
        for config in (jobs / job).glob("*__*/config.json"):
            result = config.parent / "result.json"
            got = measure(result, logged, strict=False) if result.is_file() else blank()
            task = got.get("trial_task") or Path(json.loads(config.read_text())["task"]["path"]).name
            mine.append(dict(got, job=job, arm=label or job, task=task, sha256=got.get("version"), env={}))
        windows = sorted(r["window"] for r in mine if "window" in r)
        if any(a[1] > b[0] for a, b in zip(windows, windows[1:])):
            raise Refused(f"{job}: trials overlap, so calls cannot be told apart by time")
        if mine:
            mine[0].update(job_trials=of_job(jobs, job), unattributed_calls=len(logged) - sum(r["calls"] for r in mine), retries=retries(jobs, job))
        for r in sorted(mine, key=lambda r: r.get("window", [math.inf])):
            r["pair"] = f"{r['task']}#{sum(x['arm'] == r['arm'] and x['task'] == r['task'] for x in rows)}"
            rows.append(r)
    return rows


def prices(text):
    p = [float(x) for x in text.split(":")]
    if len(p) != 3 or p[0] <= 0 or min(p) < 0:
        raise ValueError("prices are IN:CACHED:OUT")
    return p


def cost(r, price):
    """Uncached input, cached input and output, in units of 1,000 uncached input tokens."""
    return [n * p / price[0] / 1000 for n, p in zip((r["prompt"] - r["cached"], r["cached"], r["tokens"]), price)]


def num(x):
    return str(x) if isinstance(x, int) else f"{x:.2f}".rstrip("0").rstrip(".")


def mean(xs):
    return sum(xs) / len(xs)


def overall(score, cost, best, cheapest, weights=(0, 50, 70, 100)):
    """The leaderboard's formula: w% score against the best, the rest cost against the cheapest."""
    points = 100 * score / best if best else 0
    return {w: (w * points + (100 - w) * 100 * cheapest / cost) / 100 for w in weights}


def board(rows, tasks, price, planned=None):
    """Score and cost per arm: means over attempts, then over tasks. Overall(w) mixes them at w% score. `planned`: trials per arm, if known, as one number or by arm.
    `finished` is false while a trial has still to run or a task has no verdict, and then a rate would be one over the lucky part."""
    arms = {}
    for r in rows:
        arms.setdefault(r["arm"], {})
        if r["status"] in SCORED:
            arms[r["arm"]].setdefault(r["task"], []).append(r)
    table = {}
    for arm, by in arms.items():
        parts = [mean([mean([cost(r, price)[i] for r in rs]) for rs in by.values()]) if by else 0 for i in range(3)]
        got = [r for rs in by.values() for r in rs]
        mine = [r for r in rows if r["arm"] == arm]
        total = max((planned.get(arm) if isinstance(planned, dict) else planned) or len(tasks), len(mine))
        table[arm] = dict(tasks=len(by), complete=set(by) >= set(tasks), trials=len(got), planned=total,
                          finished=set(by) >= set(tasks) and len(mine) >= total and not any(map(is_open, mine)), parts=parts, cost=sum(parts),
                          score=mean([mean([r["passed"] for r in rs]) for rs in by.values()]) if by else 0,
                          total=sum(sum(cost(r, price)) for r in got), solves=sum(r["passed"] for r in got),
                          retries=sum(r.get("retries", 0) + len(attempts(r)) for r in rows if r["arm"] == arm),
                          peak=[r["peak_prompt"] for r in got], overall=None,
                          seconds=[sum(r.get(k) or 0 for r in got) for k in ("seconds", "agent_s")])
    full = [a for a in table.values() if a["finished"]]
    best, cheapest = max((a["score"] for a in full), default=0), min((a["cost"] for a in full), default=0)
    for a in full:
        a["overall"] = overall(a["score"], a["cost"], best, cheapest)
    return table


def board_text(rows, tasks, price, scored=True, planned=None):
    """`scored`: False for a run that is no score. It then shows what was solved and used, and no rate or overall figure."""
    out = [f"## {'Score' if scored else 'Solves'} and cost, {len(tasks)} tasks", "",
           "Relative cost units, not dollars: 1 is 1,000 uncached input tokens, at in:cached:out = "
           + ":".join(num(p) for p in price) + ". " + ("Score and cost per trial are means over a task's attempts, then over tasks. Overall N = N% score, the rest cost, against the best arm here. " if scored
              else "Cost per trial is the mean over a task's attempts, then over tasks. ") + "Retries are attempts that were thrown away and run again; their calls are not in the cost. Model s and Agent s are totals: time in model calls, and from the agent's start to its end.", "",
           "| Arm | Tasks | Trials | Retries | Solves | Score % | Cost/trial | Uncached in | Cached in | Output | Total cost | Model s | Agent s "
           "| Peak prompt, mean | max | Overall 0 | 50 | 70 | 100 |", "|---|" + "---:|" * 18]
    drop = () if scored else (6, 16, 17, 18, 19)  # Score % and the overall columns
    partial = []
    for arm, a in board(rows, tasks, price, planned).items():
        overall = [f"{x:.1f}" for x in a["overall"].values()] if a["overall"] else ["unfinished"] * 4
        if not a["finished"]:
            partial.append(f"- {arm}: solved {a['solves']} of {a['trials']} finished of {a['planned']} planned")
        peak = [str(round(mean(a["peak"]))), str(max(a["peak"]))] if a["peak"] else ["-", "-"]
        out.append(f"| {arm} | {a['tasks']} | {a['trials']} | {a['retries']} | {a['solves']} | {format(100 * a['score'], '.1f') if a['finished'] else 'unfinished'} | "
                   + " | ".join([f"{x:.1f}" for x in (a["cost"], *a["parts"])] + [f"{x:.0f}" for x in (a["total"], *a["seconds"])] + peak + overall) + " |")
    text = "\n".join(out[:4] + ["|".join(x for i, x in enumerate(line.split("|")) if i not in drop) for line in out[4:]])
    return text + ("\n\nUnfinished, so without a rate. Finished means that the trial has a verdict:\n\n" + "\n".join(partial) if partial else "")


def sign_test(wins, losses):
    """Exact two-sided p for wins against losses at even odds."""
    n = wins + losses
    return min(1.0, 2 * sum(math.comb(n, k) for k in range(min(wins, losses) + 1)) / 2 ** n)


def bootstrap(diffs):
    return paired_bootstrap(dict(enumerate(diffs)), dict.fromkeys(range(len(diffs)), 0))


def interval(diffs):
    if len(diffs) < 5:
        return f"no interval from {len(diffs)}, too few"
    b = bootstrap(diffs)
    return f"{b['diff']:+.2f}, 95% interval [{b['lo']:+.2f}, {b['hi']:+.2f}]"


def pair_up(rows):
    """Every pair started, and the pairs in which both trials have a verdict."""
    pairs = {}
    for r in rows:
        pair = pairs.setdefault(r["pair"], {})
        if r["arm"] in pair or any(x["task"] != r["task"] for x in pair.values()):
            raise Refused(f"{r['job']} does not pair with its neighbour")
        pair[r["arm"]] = r
    return pairs, [p for p in pairs.values() if len(p) == 2 and all(x["status"] in SCORED for x in p.values())]


def policy(options):
    try:
        values = vars(paired_rule.Plan(**options))
        if values["mode"] == "replicate":
            values.pop("mode")
            values.pop("screen_net")
        return values
    except (ValueError, TypeError) as exc:
        raise Refused("invalid solves-v2 plan") from exc


def observations(rows, a, b, price):
    pairs, _ = pair_up(rows)
    for pair in pairs.values():
        if set(pair) != {a, b}:
            raise Refused("missing arm")
        x, y = pair[a], pair[b]
        if any(r["status"] not in SCORED for r in (x, y)):
            yield paired_rule.Pair(x["task"], None, None)
            continue
        elapsed = lambda r: r["agent_s"] if r.get("agent_s") is not None else r["window"][1] - r["window"][0]
        yield paired_rule.Pair(x["task"], x["passed"], y["passed"], sum(cost(x, price)), sum(cost(y, price)), elapsed(x), elapsed(y))


def decide(rows, a, b, price, *, settings=None, prior=(), second=False):
    """Score all batches together. Cost and elapsed seconds only break observed solve ties."""
    identity = deployment(rows)
    if not identity:
        rows = [dict(r, status="infra") for r in rows]
    data = [*prior, *observations(rows, a, b, price)]
    plan = paired_rule.Plan(**(settings if settings is not None else {"batch": len(data)}))
    out = paired_rule.decide(data, plan, second=second)
    out["deployment"] = identity
    both = out["retained"]
    out.update(tasks=sorted({p.task for p in data if p.old is not None and p.new is not None}),
               solves={a: both + out["lost"], b: both + out["won"]},
               cost=dict(zip((a, b), out["cost"])), seconds=dict(zip((a, b), out["seconds"])),
               cost_both_solved={a: sum(p.old_cost for p in data if p.old and p.new),
                                 b: sum(p.new_cost for p in data if p.old and p.new)})
    return out


def legacy_decide(rows, a, b, price, confirm=()):
    """The accept rule for candidate b against reference a (skills/agent-optimisation, "Accept rule")."""
    done = pair_up(rows)[1]
    by_task = {}
    for p in done:
        by_task.setdefault(p[a]["task"], []).append(p)
    by_task = dict(sorted(by_task.items()))  # the same resampling as the report
    spent = lambda pairs, x: sum(sum(cost(p[x], price)) for p in pairs)
    won, lost = (sum(p[x]["passed"] > p[y]["passed"] for p in done) for x, y in ((b, a), (a, b)))
    both = [p for p in done if p[a]["passed"] and p[b]["passed"]]
    out = dict(pairs=len(done), tasks=sorted(by_task), solves={x: sum(p[x]["passed"] for p in done) for x in (a, b)},
               won=won, lost=lost, p=round(sign_test(won, lost), 4), cost={x: round(spent(done, x), 2) for x in (a, b)},
               cost_both_solved={x: round(spent(both, x), 2) for x in (a, b)}, cost_ci=None, ci_over=None)

    def verdict(name, reason):
        return dict(out, verdict=name, reason=reason)
    if len(done) < MIN_PAIRS:
        return verdict("repeat", f"{len(done)} complete pairs, the rule needs {MIN_PAIRS}")
    task_diffs = lambda f: [mean([f(p[b]) - f(p[a]) for p in ps]) for ps in by_task.values()]
    wide = len(by_task) >= MIN_TASKS
    unit = (lambda r: sum(cost(r, price)))
    ci = bootstrap(task_diffs(unit) if wide else [unit(p[b]) - unit(p[a]) for p in done])
    out.update(cost_ci=[round(ci[k], 2) for k in ("diff", "lo", "hi")], ci_over="tasks" if wide else "pairs")
    if lost - won >= 2:
        return verdict("rejected", f"solves guardrail: pairs won {won}, lost {lost}")
    if confirm and set(by_task) == set(confirm) and out["p"] < 0.05 and won > lost and out["cost"][b] <= 1.1 * out["cost"][a] \
            and bootstrap(task_diffs(lambda r: r["passed"]))["lo"] > 0:
        return verdict("accepted", f"higher solve rate on the confirm list: pairs won {won}, lost {lost}")
    if ci["hi"] >= 0:
        return verdict("rejected", "no cost saving shown: the 95% interval reaches 0")
    if not both:
        return verdict("rejected", "cheaper, but no pair was solved by both")
    # A pair that only the candidate failed counts when it was dearer and never as a saving. So one more solve cannot hurt.
    extra = [d if p[b]["passed"] else max(d, 0) for p in done if p[a]["passed"] for d in [unit(p[b]) - unit(p[a])]]
    if round(sum(extra), 2) > 0:
        return verdict("rejected", "cheaper only where a trial failed")
    if not wide:
        return verdict("repeat", f"cheaper on {len(by_task)} tasks only, the rule needs {MIN_TASKS}")
    return verdict("accepted", f"lower cost, no solve claim: pairs won {won}, lost {lost}")


def paired_text(rows, a, b, price, planned=None):
    """Candidate b against reference a. `planned`: number of pairs in the schedule."""
    pairs, done = pair_up(rows)
    out = [f"## {b} against {a}", "",
           f"{len(done)} complete pairs of {planned or len(pairs)}. Cells are {a} / {b}, over complete pairs only.", "",
           "| Task | Pairs | Solves | Timeouts | Calls | Completion tok | Model s | Prompt tok | Cached tok | Cost | Peak prompt |",
           "|---|" + "---:|" * 10]

    def line(name, group):
        cells = []
        for f in (lambda r: r["passed"], lambda r: int(r["status"] == "timeout"), *(lambda r, k=k: r[k] for k in COUNTS),
                  lambda r: sum(cost(r, price))):
            cells.append(" / ".join(num(sum(f(p[x]) for p in group)) for x in (a, b)))
        cells.append(" / ".join(str(max(p[x]["peak_prompt"] for p in group)) for x in (a, b)))
        out.append(f"| {name} | {len(group)} | " + " | ".join(cells) + " |")

    by_task = {}
    for p in done:
        by_task.setdefault(p[a]["task"], []).append(p)
    for task in sorted(by_task):
        line(task, by_task[task])
    if done:
        line("all, weighted by pairs", done)

    split = [p for p in done if p[a]["passed"] != p[b]["passed"]]
    wins = sum(p[b]["passed"] for p in split)
    out += ["", f"Discordant pairs: {len(split)}"]
    for p in split:
        won, lost = (b, a) if p[b]["passed"] else (a, b)
        out.append(f"- {p[a]['task']}: {won} solved, {lost} did not ({p[a]['job']}, {p[b]['job']})")
    p_value = sign_test(wins, len(split) - wins)
    out += ["", "Uncertainty:",
            f"- Solves: {b} won {wins}, lost {len(split) - wins}; exact two-sided sign test p = {p_value:.3f}. "
            + ("No solve difference is established." if p_value >= 0.05 else
               "Unlikely at even odds, if the pairs were independent and their number fixed in advance.")
            + (" Fewer than 6 discordant pairs cannot reach p < 0.05." if len(split) < 6 else "")]
    for name, f in (("Calls", lambda r: r["calls"]), ("Cost", lambda r: sum(cost(r, price)))):
        out.append(f"- {name} per pair, {b} minus {a}, resampling pairs: {interval([f(p[b]) - f(p[a]) for p in done])}.")
        if len(done) > len(by_task):
            means = [mean([f(p[b]) - f(p[a]) for p in g]) for _, g in sorted(by_task.items())]
            out.append(f"- {name}, each task equal, resampling tasks: {interval(means)}.")
    if len(done) > len(by_task):
        out.append("- Repeats of one task are not independent, so the pair intervals are too narrow for a claim about other tasks.")
    out += ["- Nothing here corrects for looking early, adding tasks after seeing results, or trying several candidates."]
    return "\n".join(out)


def standing(rows, a, b, price, rounds=10000, decides=True):
    """How far the leaderboard's overall score of b against a depends on the tasks that happen to be in the list."""
    by_task = {}
    for p in pair_up(rows)[1]:
        by_task.setdefault(p[a]["task"], []).append(p)
    out = [f"## {b} against {a}, overall", ""]
    if len(by_task) < MIN_TASKS:
        return "\n".join(out + [f"No interval from {len(by_task)} tasks, too few."])
    per = [[(mean([p[x]["passed"] for p in ps]), mean([sum(cost(p[x], price)) for p in ps])) for x in (a, b)] for _, ps in sorted(by_task.items())]

    def ahead(sample):
        (sa, ca), (sb, cb) = ([mean([t[x][k] for t in sample]) for k in (0, 1)] for x in (0, 1))
        one, two = (overall(s, c, max(sa, sb), min(ca, cb)) for s, c in ((sa, ca), (sb, cb)))
        return {"Score": 100 * (sb - sa), **{f"Overall {w}": two[w] - one[w] for w in (70, 50)}}
    now, rng = ahead(per), random.Random(0)
    drawn = [ahead([rng.choice(per) for _ in per]) for _ in range(rounds)]
    for name, x in now.items():
        xs = sorted(d[name] for d in drawn)
        lo, hi = xs[int(0.025 * rounds)], xs[int(0.975 * rounds) - 1]
        out.append(f"- {name}: {b} minus {a} {x:+.1f} points, 95% interval over tasks [{lo:+.1f}, {hi:+.1f}]"
                   + (". This decides nothing (see the rules)." if not decides else ", so neither is shown to be ahead." if lo <= 0 <= hi else f", so {b if x > 0 else a} is ahead on tasks like these."))
    if all(len(ps) == 1 for ps in by_task.values()):
        out.append("- Each task was tried once per arm. A second run of the same harness flips some tasks by itself, so one task proves nothing, "
                   "and the interval is about this one run of each.")
    return "\n".join(out)


def ratio(per, rounds=10000):
    """The second cost over the first, from (first, second) per task, with a 95% interval from drawing whole tasks and the share of
    random swaps of the two harnesses, task by task, that give a ratio as far from 1. The interval alone leaves out 1 too often
    (7 to 12% of the time for equal harnesses on 20 to 88 tasks). The swaps do so in 5%."""
    if len(per) < MIN_TASKS:
        return None
    rng, at = random.Random(0), lambda s: sum(y for _, y in s) / sum(x for x, _ in s)
    xs = sorted(at([rng.choice(per) for _ in per]) for _ in range(rounds))
    far, swaps = abs(math.log(at(per))) - 1e-12, 0
    for _ in range(rounds):
        swaps += abs(math.log(at([(x, y) if rng.random() < 0.5 else (y, x) for x, y in per]))) >= far
    return at(per), xs[int(0.025 * rounds)], xs[int(0.975 * rounds) - 1], (swaps + 1) / (rounds + 1)


def verdict(rows, exp, a, b, price):
    """Harness b against a by the rules fixed before the first trial. The words follow from the numbers alone."""
    n, size = exp["rules"]["rounds"], len(exp["tasks"]) // exp["rules"]["rounds"]
    done, planned, unit = pair_up(rows)[1], len(exp["tasks"]), lambda r: sum(cost(r, price))
    out = [f"## {b} against {a}, by the rules fixed before the first trial", "",
           f"| Round | Pairs | Solves {a} | Solves {b} | Cost {a} | Cost {b} |", "|---|" + "---:|" * 5]
    for i in range(n):
        got = [p for p in done if p[a]["pair"] // size == i]
        out.append(f"| {i + 1} | {len(got)} of {size} | " + " | ".join([str(sum(p[x]["passed"] for p in got)) for x in (a, b)]
                                                                     + [f"{sum(unit(p[x]) for p in got):.0f}" for x in (a, b)]) + " |")
    tasks = {}
    for p in done:
        tasks.setdefault(p[a]["task"], []).append(p)
    won, lost = (sum(p[x]["passed"] > p[y]["passed"] for p in done) for x, y in ((b, a), (a, b)))
    ended = len(rows) == 2 * planned and not any(map(is_open, rows))
    out.append("")
    if not ended:
        return "\n".join(out + [f"- **No verdict yet.** The rule is applied once, after the last round. {len(done)} of {planned} pairs are finished; {b} alone solved {won} of them, {a} alone {lost}."])
    if len(tasks) < MIN_TASKS:
        return "\n".join(out + [f"No verdict: only {len(tasks)} tasks have a complete pair."])
    gap, p = bootstrap([mean([x[b]["passed"] - x[a]["passed"] for x in ps]) for _, ps in sorted(tasks.items())]), sign_test(won, lost)
    facts = (f"{b} minus {a} {100 * gap['diff']:+.1f} points, 95% interval over whole tasks [{100 * gap['lo']:+.1f}, {100 * gap['hi']:+.1f}]; "
             f"pairs only {b} solved {won}, only {a} {lost}, sign test p = {p:.3f}")
    if len(done) < COVERED * planned:
        word = f"**No verdict:** {planned - len(done)} of {planned} pairs are missing, more than the rules allow"
    elif p < 0.05 and gap["lo"] > 0 or p < 0.05 and gap["hi"] < 0:
        word = f"**{b if gap['diff'] > 0 else a} wins on solves**"
    else:
        word = "**Too close to call on solves**"
    out.append(f"- {word}: {facts}.")
    both = {t: got for t, ps in tasks.items() if (got := [x for x in ps if x[a]["passed"] and x[b]["passed"]])}
    for name, group in ((f"all {len(tasks)} tasks", tasks), (f"the {sum(map(len, both.values()))} pairs both solved, on {len(both)} tasks", both)):
        got = ratio([tuple(mean([unit(x[y]) for x in ps]) for y in (a, b)) for _, ps in sorted(group.items())])
        if got is None:
            out.append(f"- Cost over {name}: too few tasks for an interval.")
            continue
        now, lo, hi, p = got
        say = ", too close to call" if lo <= 1 <= hi or p >= 0.05 else f", {b if now < 1 else a} is cheaper"
        out.append(f"- Cost over {name}: {b} costs {now:.2f} times what {a} costs, 95% interval over whole tasks [{lo:.2f}, {hi:.2f}], swap test p = {p:.3f}{say}.")
    return "\n".join(out)


def history(exp):
    """How often awl has been run on each of these tasks before."""
    if "earlier" not in exp:
        return "awl's earlier trials on these tasks were not counted."
    n = {t: exp["earlier"].get(t, 0) for t in dict.fromkeys(exp["tasks"])}
    used = [f"{t} {k}" for t, k in sorted(n.items(), key=lambda x: -x[1]) if k]
    return (f"awl's earlier trials on these tasks, counted in this lab's saved jobs when the experiment was written: {sum(n.values())} on {len(used)} of {len(n)} tasks. "
            + (", ".join(used) + ". " if used else "") + f"No saved trial on the other {len(n) - len(used)}.")


def unseen(exp):
    """The tasks awl had no saved trial on, and was not developed with, when the experiment was written."""
    return [t for t in dict.fromkeys(exp["tasks"]) if not exp["earlier"].get(t) and t not in board_setup.worked_on()]


def unseen_text(rows, exp, price):
    """A full run's solves on the tasks that awl never saw, for every harness on the same tasks."""
    tasks = unseen(exp)
    if not tasks:
        return "awl had been run on every one of these tasks before, so there is no result on tasks it never saw."
    return f"Only the {len(tasks)} tasks awl had never been run on:\n\n" + board_text([r for r in rows if r["task"] in tasks], tasks, price, planned=sum(t in tasks for t in exp["tasks"]))


def without_verdict(rows):
    """For a release check: every attempt that got no verdict, the thrown-away ones too, counted and by name."""
    ran = [dict(x, task=r["task"]) for r in rows for x in (*attempts(r), r) if x["status"] != "pending"]
    lost = [x for x in ran if x["status"] not in SCORED]
    return f"Attempts without a verdict: {len(lost)} of {len(ran)}" + "".join(f"\n- {x['job']} {x['task']}: {x['reason']}" for x in lost)


def notes(rows, price=(0.15, 0.03, 0.5)):
    out = ["## Trials to read", ""]
    lost = [r for r in rows if r["status"] == "infra"]
    out.append(f"Infrastructure gaps, left out above: {len(lost)}")
    out += [f"- {r['job']} {r['task']}: {r['reason']}" + (f" ({r['calls']} calls, cost {sum(cost(r, price)):.0f})" if fair(r) else "") for r in lost]
    if owed := [r for r in rows if again(r, r)]:
        out.append("To be run again when the run goes on: " + ", ".join(f"{r['job']} {r['task']}" for r in owed))
    waiting = [r for r in rows if r["status"] == "pending"]
    if waiting:
        out.append("No result yet: " + ", ".join(f"{r['job']} {r['task']}" for r in waiting))
    out += ["", "Not solved, with the number of failing verifier tests. Their names stay out of every page:"]
    misses = [r for r in rows if r["status"] in SCORED and not r["passed"]]
    out += [f"- {r['arm']} {r['task']} {r['job']}{' (timeout)' if r['status'] == 'timeout' else ''}: "
            + (str(len(r["failed_tests"])) if r["failed_tests"] else "not recorded") for r in misses] or ["- none"]
    out.append("")
    if first := [dict(x, arm=r["arm"], task=r["task"]) for r in rows for x in attempts(r)]:
        out.append("Attempts that the model server or the machine spoiled, or that were stopped with the script, thrown away and run again. Their calls are in no figure above:")
        for arm in dict.fromkeys(x["arm"] for x in first):
            mine = [x for x in first if x["arm"] == arm]
            out.append(f"- {arm}: {len(mine)} attempts, {sum(x['calls'] for x in mine)} calls, cost {sum(sum(cost(x, price)) for x in mine):.0f}. " + "; ".join(f"{x['job']} {x['task']}: {x['reason']}" for x in mine))
    if watched := [r for r in rows if fair(r) and r["status"] != "pending"]:
        out.append(f"Busy means {BUSY}.")
        hit = [r for r in watched if r.get("load") and busy(r["load"])]
        out += [f"- busy: {r['arm']} {r['task']} {r['job']}, load {r['load']['start']} at the start, {r['load']['end']} at the end, {r['load']['mean']} on average, "
                f"{r['load']['least_free_gb']} GB of memory available at the lowest" for r in hit] or ["- no trial ran on a busy machine"]
        if unknown := [r["job"] for r in watched if not r.get("load")]:
            out.append("- load not recorded: " + ", ".join(unknown))
    if any(r["status"] == "timeout" for r in rows):
        out.append("A timed-out trial's cost stops near the deadline, so it understates what a finish would have cost.")
    for key, text in (("failed_calls", "calls with a status other than 200"),
                      ("late_calls", "calls started after the agent's timeout or exit, counted in its cost"),
                      ("estimated_calls", "calls whose token counts are estimated or lack a cached count"),
                      ("unchecked", "passes without a trajectory.json, to be checked by hand"),
                      ("retries", "attempts that Harbor threw away and ran again"),
                      ("unattributed_calls", "calls outside every trial (retried attempts), not counted")):
        if hit := [r for r in rows if r.get(key)]:
            out.append(f"{sum(r[key] for r in hit)} {text}: " + ", ".join(
                r["job"] if key in ("retries", "unattributed_calls") else f"{r['arm']} {r['task']}" for r in hit))
    return "\n".join(out)


def report(rows, ref=None, tasks=None, planned=None, price=(0.15, 0.03, 0.5), exp=None):
    """Markdown for measured rows: score and cost of every arm, then each arm paired against `ref`."""
    arms = {}
    for r in rows:
        arms.setdefault(r["arm"], set())
        if r["sha256"] is not None:  # --jobs: a trial that has not got far enough to name its version
            arms[r["arm"]].add((r["sha256"], json.dumps(r["env"], sort_keys=True)))
    mixed = [f"{a}: " + ", ".join(s + " " + e for s, e in sorted(v)) for a, v in arms.items() if len(v) > 1]
    if mixed:
        raise Refused("a label stands for more than one binary or setting: " + "; ".join(mixed))
    if ref is None:
        ref = next(iter(arms), None)
    if ref not in arms:
        raise Refused(f"no arm {ref} in {list(arms)}")
    tasks = tasks or sorted({r["task"] for r in rows})
    scored = not (exp and "purpose" in exp)
    out = ["Arms: " + "; ".join(f"**{a}** `{s}` env {e}" for a, v in arms.items() for s, e in v)]
    each = planned or {a: max(len(tasks), sum(r.get("job_trials", 0) for r in rows if r["arm"] == a)) for a in arms}
    out.append(board_text(rows, tasks, price, scored, each))
    ended = not any(map(is_open, rows)) and len(rows) >= (planned * len(exp["arms"] if exp else arms) if planned else sum(r.get("job_trials", 0) for r in rows))
    pair = lambda x: [r for r in rows if r["arm"] in (ref, x)]
    if exp and "policy" in exp:
        out.append("Batch only. See the cumulative paired verdict in the ledger.")
    if exp and "rules" in exp:
        out[1:1] = ["Rules, fixed before the first trial (" + rules_hash(exp)[:12] + "):\n\n" + "\n".join("- " + x for x in exp["rules"]["text"]),
                    *([] if "purpose" in exp else [verdict(pair(x), exp, ref, x, price) for x in arms if x != ref])]
        out[:0] = [f"**{PURPOSES[exp['purpose']]}**"] if "purpose" in exp else []
        out += [without_verdict(rows)] if exp.get("purpose") == "check" else []
        out.append(history(exp))
        if scored and "setup" in exp and "earlier" in exp:
            out.append(unseen_text(rows, exp, price))
    if any(r.get("mixed") for r in rows):
        shared = [t for t in tasks if {r["arm"] for r in rows if r["task"] == t and r["status"] in SCORED} == set(arms)]
        if ended and shared and len(shared) < len(tasks):  # one gap must not cost the whole comparison
            out += ["Not every arm has a verdict on every task. The same over the tasks that do:",
                    board_text([r for r in rows if r["task"] in shared], shared, price, scored, sum(t in shared for t in exp["tasks"]) if exp else None)]
        out += [standing(pair(x), ref, x, price, decides=not (exp and "rules" in exp)) for x in arms if x != ref and scored and ended]
    out += [paired_text(pair(x), ref, x, price, planned) for x in arms if x != ref]
    return "\n\n".join(out + [notes(rows, price)])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("check", "run", "report"))
    ap.add_argument("experiment", nargs="?")
    ap.add_argument("--lab", type=Path, default=Path(__file__).resolve().parents[1], help="harness-lab checkout with jobs/ and cache/")
    ap.add_argument("--rows", nargs="+", help="report: row files of the old cycle scripts")
    ap.add_argument("--jobs", nargs="+", help="report: LABEL=JOB, whole Harbor jobs")
    ap.add_argument("--tasks", type=Path, help="report --jobs: task list for coverage (default: every task seen)")
    ap.add_argument("--ref", help="report: the reference arm's label (default: the first arm)")
    ap.add_argument("--price", type=prices, default=prices("0.15:0.03:0.5"), help="report: IN:CACHED:OUT, default 0.15:0.03:0.5")
    ap.add_argument("--round", type=int, help="run: only this round of an experiment with rules")
    o = ap.parse_intermixed_args(argv)
    if sum(map(bool, (o.experiment, o.rows, o.jobs))) != 1 or (o.command != "report" and not o.experiment):
        ap.error("give an experiment file, or --rows or --jobs with report")
    lab = o.lab.resolve()
    jobs = lab / "jobs"
    try:
        if not o.experiment:
            rows = old_rows(o.rows, jobs) if o.rows else job_rows(o.jobs, jobs)
            print(report(rows, o.ref, read_list(o.tasks) if o.tasks else None, price=o.price))
            return 0
        if o.command == "report":
            exp, rows = measured(o.experiment, lab)
            print(report(rows, o.ref or exp["arms"][0]["label"], list(dict.fromkeys(exp["tasks"])), len(exp["tasks"]), o.price, exp))
            return 0
        exp = load(o.experiment, lab)
        only = None
        if o.round is not None:
            size = len(exp["tasks"]) // exp.get("rules", {"rounds": 1})["rounds"]
            only = range(size * (o.round - 1), size * o.round)
            if o.round < 1 or only[-1] >= len(exp["tasks"]):
                raise Refused(f"there is no round {o.round}")
        state_path = lab / "scorecard/filled" / f"ab-{exp['name']}.json"
        state = read_state(state_path)
        repo = awl_repo()
        adapter = repo / "arena/harbor/awl_agent.py"
        trials = plan(exp, adapter_of({k: exp[k] for k in ("setup",) if k in exp}, repo))
        if bad := check(exp, trials, state, lab, adapter.read_text()):
            raise Refused("\n".join(bad))
        print(f"ok: {len(trials)} trials, {trials[0]['job']} to {trials[-1]['job']}, {len(state)} already started")
        if o.command == "run":
            run(exp, trials, state_path, lab, repo, only)
        elif other_harbor():
            print("note: a harbor run is using the model slot now")
        return 0
    except (Refused, OSError, ValueError) as e:
        print(f"ab: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
