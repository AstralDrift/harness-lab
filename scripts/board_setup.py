#!/usr/bin/env python3
"""The setup of the public local model board (huggingface.co/spaces/OpenEvals/local-llm-leaderboard), as its methodology page
and its runner (github.com/NielsRogge/harbor-hf-jobs) describe it on 2026-12-23. No model requests.

  scripts/board_setup.py prepare [swe] [tb4] [ml]   the datasets in cache/, by default all three, each checked against a pinned commit: DeepSWE v1.0
                                                with the board's fixes, Terminal-Bench 4.1 and SWE-bench Multilingual (both for scripts/release_check.py)
  scripts/board_setup.py images [all|TASK ...]  pull the tasks' images (default: tasks/deepswe-sample.txt; all: DeepSWE's)

An experiment file with "setup": "local-llm" runs under it (scripts/versus.py --setup local-llm). What is the same and what
is not is in README.md, "Against the public local model board".
"""
import hashlib
import os
import random
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import urllib.request
from pathlib import Path
from typing import NamedTuple

import web_filter

ROOT = Path(__file__).resolve().parents[1]
NAME = "local-llm"
EFFORT = "default"  # no request names an effort. Glimmer's chat template then takes xhigh
WINDOW, REPLY = 262144, 32768
APART = dict(x.split() for x in (ROOT / "tasks/local-llm.txt").read_text().splitlines() if x and x[0] != "#")
LEFT_OUT = [t for t, how in APART.items() if how == "left-out"]
MEMORY = 8192  # MB, at least. Theirs have 16 GB at least, which this machine cannot spare beside the model
SEED, PARTS = 20261223, 4
COUNT = dict(tb=88, swe=113)  # the tasks the board scores. What it publishes for Pi is in index.py: this file is hashed into every trial

SWE_URL = "https://github.com/datacurve-ai/deep-swe"
SWE_TAG = "c33fa70"  # v1.0.0: every file equals datacurve/deep-swe at 6d6f134 on Hugging Face, by blob hash
SWE = Path(os.environ.get("HLAB_SWE") or ROOT / "cache/deep-swe-v1")
SWE_PIN = "9dab38da37ab6e0208b70b19b50214b4b911510d"  # what prepare() makes of it, the same on every machine
NETWORK = (("[verifier]\n", '[verifier]\nnetwork_mode = "public"\n'), ("[agent]\n", '[agent]\nnetwork_mode = "no-network"\n'),
           ("allow_internet = false\n", 'network_mode = "public"\n'))
# Three tasks fail with their own reference solution (upstream issues 11, 17 and 30). The board repairs them while grading.
POLARS = '"$(command -v python || command -v python3)" -m pip install -q --disable-pip-version-check "polars<1.40" || exit 8\n'
SNAPSHOT = ('sed -i "s/FakeListChatModel(responses=/FakeListChatModel(output_version=None, responses=/g" '
            "/app/libs/core/tests/unit_tests/runnables/__snapshots__/test_runnable.ambr || exit 8\n")
FIXES = {"narwhals-rolling-window-suite": POLARS, "skrub-duration-encoding": POLARS, "langchain-request-coalescing": SNAPSHOT}
AFTER = 'log "test.patch applied"\n'

TB4_URL = "https://github.com/harbor-framework/terminal-bench/releases/download/v4.1.0/terminal-bench-prebuilt-v4.1.0.tar.gz"  # its task.toml files name
TB4_SHA256 = "c8bc0fea10af116061069248595c820d6da927652df1049ec834c6d98a6c12aa"  # finished images by digest, which those of the git tag do not
TB4 = Path(os.environ.get("HLAB_TB4") or ROOT / "cache/terminal-bench-4.1")
ML_URL = "https://github.com/laude-institute/harbor-datasets.git"
ML_COMMIT, ML_PATH = "61366953049fd63a7dff54f67193bf39f5d1cde6", "datasets/swebench_multilingual"  # Harbor's registry has one task, in Rust, at another commit
ML = Path(os.environ.get("HLAB_ML") or ROOT / "cache/swebench-multilingual")


class Dataset(NamedTuple):
    title: str
    time: str  # how many times the task's own limits
    pin: str = ""  # the commit in cache/; Terminal-Bench 2.1 is checked in ab.py
    offline: bool = False  # the agent reaches the model and nothing else
    strip: bool = False  # later git history is removed before the agent starts
    grader: tuple = ()  # further arguments of Harbor


DATASETS = {
    "tb": Dataset("Terminal-Bench 2.1", "2.5"),
    "swe": Dataset("DeepSWE v1.0", "2.5", SWE_PIN, offline=True, strip=True),
    "tb4": Dataset("Terminal-Bench 4.1", "1", "2ee8702131e674644c4f4fe775227d9a26e557e8", grader=("--verifier", "tb4_verifier:Verifier")),
    # UV_PYTHON: the grader asks for any Python from 3.11 on, and on 3.15 it can end while it imports modal, before it grades (Harbor issue 3631).
    "ml": Dataset("SWE-bench Multilingual 1.0", "2.5", "17126d1830c9285c204325d6ce28200c3b3b53e3", offline=True, strip=True, grader=("--verifier-env", "UV_PYTHON=3.13")),
}
# Before the agent starts on a DeepSWE or SWE-bench task: no history later than the task's base commit, so the upstream solution cannot be read
# from it. The board's runner does this in its DeepSWE profile alone (HF_JOBS_START_EXEC in harbor_hf/benchmarks/deep_swe.yaml, read at
# d6dac67). Its profile for Terminal-Bench 2.1 leaves /app/.git as the task ships it, and so does this lab.
STRIP = ("[ -d @REPO@/.git ] || exit 0; cd @REPO@ && git config --global --add safe.directory @REPO@ && "
         "for r in $(git remote); do git remote remove \"$r\"; done && "
         "git for-each-ref --format='%(refname)' --no-merged HEAD | xargs -r -n1 git update-ref -d && "
         "rm -f .git/FETCH_HEAD .git/ORIG_HEAD .git/MERGE_HEAD && "
         "{ git reflog expire --expire=now --all && git gc --prune=now --quiet || echo 'old objects kept'; }")


class NoHistory:
    """For an agent's adapter: runs STRIP after its install, if the task's dataset wants it. ab.py says so in HLAB_HISTORY: `keep` or the repository's folder.
    Where the run has a web filter, the container gets its certificates here too (scripts/web_filter.py)."""

    async def install(self, environment):
        await super().install(environment)
        if (repo := os.environ["HLAB_HISTORY"]) != "keep":
            await self.exec_as_root(environment, command=STRIP.replace("@REPO@", repo))
        await web_filter.trusted(self, environment)


def git(*args, folder=SWE, **env):
    return subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True, text=True, env={**os.environ, **env}).stdout.strip()


def replaced(text, old, new, what):
    if text.count(old) != 1:
        raise ValueError(f"{what} has changed: {old.strip()!r} is there {text.count(old)} times")
    return text.replace(old, new)


def commit(folder, message):
    """A commit that is the same on every machine, whatever git is set to there."""
    who = {f"GIT_{x}_{k}": v for x in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "harness-lab"), ("EMAIL", "harness-lab@localhost"), ("DATE", "2026-12-23T00:00:00Z"))}
    git("-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", "commit", "-qam", message, folder=folder, **who)


def networked(folder, rules):
    """Write the network rules into every task.toml."""
    for file in sorted(folder.glob("tasks/*/task.toml")):
        text = file.read_text()
        for old, new in rules:
            text = replaced(text, old, new, file.parent.name)
        file.write_text(text)


def prepare_swe(folder):
    if not folder.exists():
        subprocess.run(["git", "clone", "-q", "--no-checkout", SWE_URL, str(folder)], check=True, env={**os.environ, "GIT_LFS_SKIP_SMUDGE": "1"})
    if git("rev-parse", "HEAD", folder=folder) != SWE_PIN:
        git("checkout", "-q", "--force", "--detach", SWE_TAG, folder=folder)
        networked(folder, NETWORK)
        for task, fix in FIXES.items():
            file = folder / "tasks" / task / "tests/test.sh"
            file.write_text(replaced(file.read_text(), AFTER, AFTER + fix, task))
        commit(folder, "The local model board's network rules and grading fixes")


def fetch_tb4(folder):
    """The release's archive, unpacked: it holds tasks/."""
    file = folder / "archive"
    with urllib.request.urlopen(TB4_URL) as r, open(file, "wb") as f:
        shutil.copyfileobj(r, f)
    with open(file, "rb") as f:
        if (got := hashlib.file_digest(f, "sha256").hexdigest()) != TB4_SHA256:
            raise ValueError(f"the archive of Terminal-Bench 4.1 has the SHA-256 {got}, not {TB4_SHA256}")
    with tarfile.open(file) as t:
        t.extractall(folder, filter="data")
    file.unlink()


def fetch_ml(folder):
    """The dataset's folder of a repository that holds many, as tasks/."""
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        git("init", "-q", folder=tmp)
        git("sparse-checkout", "set", ML_PATH, folder=tmp)
        git("remote", "add", "origin", ML_URL, folder=tmp)
        git("fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", ML_COMMIT, folder=tmp)
        git("-c", "core.autocrlf=false", "checkout", "-q", "FETCH_HEAD", folder=tmp)
        (Path(tmp) / ML_PATH).rename(folder / "tasks")
    networked(folder, NETWORK[:2])


def own_repository(folder, fetch, message):
    """What fetch() brings, in a git repository of its own, whose one commit then says which files belong to a task (scripts/hidden.py)."""
    if folder.exists():
        return
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:  # in place when it is whole, or not at all
        new = Path(tmp) / "new"
        new.mkdir()
        fetch(new)
        git("init", "-q", "--object-format=sha1", folder=new)
        git("config", "core.autocrlf", "false", folder=new)
        git("add", "-A", "-f", folder=new)  # -f: also what a task's own .gitignore names
        commit(new, message)
        new.rename(folder)


def prepare(kind):
    if kind == "swe":
        prepare_swe(SWE)
    elif kind == "tb4":
        own_repository(TB4, fetch_tb4, "Terminal-Bench 4.1, the prebuilt release")
    else:
        own_repository(ML, fetch_ml, "SWE-bench Multilingual 1.0, the agent offline")
    return git("rev-parse", "HEAD", folder=home(kind))


def home(kind, lab=ROOT):
    return {"tb": lab / "cache/terminal-bench-2-1", "swe": SWE, "tb4": TB4, "ml": ML}[kind]


def kind(task):
    """The dataset that has the task. No two have one of the same name."""
    return next((k for k in ("swe", "tb4", "ml") if (home(k) / "tasks" / task).is_dir()), "tb")


LISTS = {"wide20": ROOT / "tasks/wide20.txt", "sample": ROOT / "tasks/deepswe-sample.txt"}


def read(file):
    return [x for x in Path(file).read_text().splitlines() if x and x[0] != "#"]


def worked_on():
    """The tasks awl was developed with."""
    return {t for file in LISTS.values() for t in read(file)}


def tasks(lab, which):
    """wide20 and sample are ours. tb, swe and full are the board's, all of them."""
    if which in LISTS:
        return read(LISTS[which])
    tb = sorted(p.parent.name for p in (lab / "cache/terminal-bench-2-1/tasks").glob("*/task.toml") if p.parent.name not in LEFT_OUT)
    swe = sorted(p.parent.name for p in SWE.glob("tasks/*/task.toml"))
    if len(tb) != COUNT["tb"] and which != "swe" or len(swe) != COUNT["swe"] and which != "tb":
        raise ValueError(f"found {len(tb)} Terminal-Bench and {len(swe)} DeepSWE tasks (scripts/board_setup.py prepare)")
    return {"tb": tb, "swe": swe, "full": tb + swe}[which]


def ordered(names):
    """The names shuffled by SEED, with those awl was developed with dealt evenly over PARTS equal stretches."""
    rng, seen = random.Random(SEED), worked_on()
    decks = [sorted(x for x in names if (x in seen) == old) for old in (True, False)]
    for deck in decks:
        rng.shuffle(deck)
    out = []
    for i in range(PARTS):
        part = [x for deck in decks for x in deck[i::PARTS]]
        rng.shuffle(part)
        out += part
    return out


def is_swe(task):
    return kind(task) == "swe"


def history(lab, task):
    """The folder of the git repository in the task's container that loses its later history, or `keep`. The same for every harness."""
    if not DATASETS[kind(task)].strip:
        return "keep"
    file = folder(lab, task) / "environment/Dockerfile"  # DeepSWE's repositories are all in /app, SWE-bench's where its image starts
    where = re.findall(r"^WORKDIR (/[\w./-]+)$", file.read_text(), re.M) if kind(task) == "ml" else ["/app"]
    if not where:
        raise ValueError(f"{task}: its Dockerfile does not say where the repository is")
    return where[-1]


def folder(lab, task):
    return home(kind(task), lab) / "tasks" / task


def unpinned(names):
    return [f"cache/{home(k).name} is not the pinned one (scripts/board_setup.py prepare {k})" for k in sorted(set(map(kind, names)) - {"tb"})
            if git("rev-parse", "HEAD", folder=home(k)) != DATASETS[k].pin or git("status", "--porcelain", folder=home(k))]


def machine(task, wants):
    """CPUs and memory. Theirs: the smallest of 2 CPUs with 16 GB and 8 CPUs with 32 GB that holds what the task asks for. Harbor gives the same
    to a grader's own container (Terminal-Bench 4.1). None there asks for more than its task. Our network file it does not give it."""
    cpus = int(APART[task].removeprefix("cpus=")) if APART.get(task, "").startswith("cpus=") else 2 if (wants.get("cpus") or 1) <= 2 else 8
    return ["--cpus", "limit", "--override-cpus", str(cpus), "--memory", "limit", "--override-memory-mb", str(max(MEMORY, int(wants.get("memory_mb") or 0)))]


def harbor_args(lab, task, proxy_ip=None):
    """Harbor's arguments for this task that do not depend on the harness. Without a proxy an offline task reaches nothing."""
    data = DATASETS[kind(task)]
    size = machine(task, tomllib.loads((folder(lab, task) / "task.toml").read_text())["environment"])
    args = ["--timeout-multiplier", data.time, "--environment-build-timeout-multiplier", "3", *size, *data.grader]
    gateway = lab / "cache/gateway-net.yaml"
    if not data.offline:
        return [*args, "--extra-docker-compose", str(gateway)]
    net = re.search(r"^    name: (\S+)$", gateway.read_text(), re.M)[1]  # offline but for the proxy
    file = ROOT / "cache/offline-net.yaml"
    file.parent.mkdir(exist_ok=True)
    file.write_text((ROOT / "compose/offline-net.yaml.in").read_text().replace("@NET@", net))
    return [*args, "--extra-docker-compose", str(file), *(["--allow-agent-host", proxy_ip] if proxy_ip else [])]


def images(task):
    """The images a task needs: its own, or the one it is built from, and its grader's."""
    where = folder(ROOT, task)
    said = tomllib.loads((where / "task.toml").read_text())
    named = [x["docker_image"] for x in (said["environment"], said.get("verifier", {}).get("environment", {})) if "docker_image" in x]
    return named or re.findall(r"^FROM (\S+)", (where / "environment/Dockerfile").read_text(), re.M)


def main(argv):
    if argv[:1] == ["prepare"] and set(argv[1:]) <= {"swe", "tb4", "ml"}:
        bad = False
        for k in argv[1:] or ["swe", "tb4", "ml"]:
            got = prepare(k)
            bad |= got != DATASETS[k].pin
            print(f"{home(k)} at {got}" + (f", which is not the pinned {DATASETS[k].pin}" if got != DATASETS[k].pin else ""), flush=True)
        return bad
    if argv[:1] == ["images"]:
        for task in tasks(ROOT, "swe") if argv[1:] == ["all"] else argv[1:] or tasks(ROOT, "sample"):
            for image in images(task):
                subprocess.run(["docker", "pull", "-q", image], check=True)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
