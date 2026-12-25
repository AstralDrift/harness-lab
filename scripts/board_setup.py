#!/usr/bin/env python3
"""The setup of the public local model board (huggingface.co/spaces/OpenEvals/local-llm-leaderboard), as its methodology page
and its runner (github.com/NielsRogge/harbor-hf-jobs) describe it on 2026-12-23. No model requests.

  scripts/board_setup.py prepare              cache/deep-swe-v1: DeepSWE v1.0 with the board's fixes, checked against a pinned commit
  scripts/board_setup.py images [all|TASK ...]  pull the tasks' images (default: tasks/deepswe-sample.txt)

An experiment file with "setup": "local-llm" runs under it (scripts/versus.py --setup local-llm). What is the same and what
is not is in README.md, "Against the public local model board".
"""
import os
import random
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "local-llm"
EFFORT = "default"  # no request names an effort. Glimmer's chat template then takes xhigh
WINDOW, REPLY = 262144, 32768
TIMES = ["--timeout-multiplier", "2.5", "--environment-build-timeout-multiplier", "3"]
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
# Before the agent starts on a DeepSWE task: no history later than the task's base commit, so the upstream solution cannot be read
# from it. The board's runner does this in its DeepSWE profile alone (HF_JOBS_START_EXEC in harbor_hf/benchmarks/deep_swe.yaml, read at
# d6dac67). Its profile for Terminal-Bench 2.1 leaves /app/.git as the task ships it, and so does this lab.
STRIP = ("[ -d /app/.git ] || exit 0; cd /app && git config --global --add safe.directory /app && "
         "for r in $(git remote); do git remote remove \"$r\"; done && "
         "git for-each-ref --format='%(refname)' --no-merged HEAD | xargs -r -n1 git update-ref -d && "
         "rm -f .git/FETCH_HEAD .git/ORIG_HEAD .git/MERGE_HEAD && "
         "{ git reflog expire --expire=now --all && git gc --prune=now --quiet || echo 'old objects kept'; }")


class NoHistory:
    """For an agent's adapter: runs STRIP after its install, if the task is one of DeepSWE's. ab.py says which it is, in HLAB_HISTORY."""

    async def install(self, environment):
        await super().install(environment)
        if os.environ["HLAB_HISTORY"] == "strip":
            await self.exec_as_root(environment, command=STRIP)


def git(*args, folder=SWE, **env):
    return subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True, text=True, env={**os.environ, **env}).stdout.strip()


def replaced(text, old, new, what):
    if text.count(old) != 1:
        raise ValueError(f"{what} has changed: {old.strip()!r} is there {text.count(old)} times")
    return text.replace(old, new)


def prepare():
    if not SWE.exists():
        subprocess.run(["git", "clone", "-q", "--no-checkout", SWE_URL, str(SWE)], check=True, env={**os.environ, "GIT_LFS_SKIP_SMUDGE": "1"})
    if git("rev-parse", "HEAD") != SWE_PIN:
        git("checkout", "-q", "--force", "--detach", SWE_TAG)
        for file in sorted(SWE.glob("tasks/*/task.toml")):
            text = file.read_text()
            for old, new in NETWORK:
                text = replaced(text, old, new, file.parent.name)
            file.write_text(text)
        for task, fix in FIXES.items():
            file = SWE / "tasks" / task / "tests/test.sh"
            file.write_text(replaced(file.read_text(), AFTER, AFTER + fix, task))
        who = {f"GIT_{x}_{k}": v for x in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "harness-lab"), ("EMAIL", "harness-lab@localhost"), ("DATE", "2026-12-23T00:00:00Z"))}
        git("-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", "commit", "-qam", "The local model board's network rules and grading fixes", **who)
    return git("rev-parse", "HEAD")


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
    return (SWE / "tasks" / task).is_dir()


def history(task):
    """What becomes of the git history in the task's container: `strip` or `keep`, the same for every harness."""
    return "strip" if is_swe(task) else "keep"


def folder(lab, task):
    return (SWE if is_swe(task) else lab / "cache/terminal-bench-2-1") / "tasks" / task


def unpinned(names):
    if any(map(is_swe, names)) and (git("rev-parse", "HEAD") != SWE_PIN or git("status", "--porcelain")):
        return ["cache/deep-swe-v1 is not the pinned one (scripts/board_setup.py prepare)"]
    return []


def machine(task, wants):
    """CPUs and memory. Theirs: the smallest of 2 CPUs with 16 GB and 8 CPUs with 32 GB that holds what the task asks for."""
    cpus = int(APART[task].removeprefix("cpus=")) if APART.get(task, "").startswith("cpus=") else 2 if (wants.get("cpus") or 1) <= 2 else 8
    return ["--cpus", "limit", "--override-cpus", str(cpus), "--memory", "limit", "--override-memory-mb", str(max(MEMORY, int(wants.get("memory_mb") or 0)))]


def harbor_args(lab, task, proxy_ip):
    """Harbor's arguments for this task that do not depend on the harness."""
    size = machine(task, tomllib.loads((folder(lab, task) / "task.toml").read_text())["environment"])
    gateway = lab / "cache/gateway-net.yaml"
    if not is_swe(task):
        return [*TIMES, *size, "--extra-docker-compose", str(gateway)]
    net = re.search(r"^    name: (\S+)$", gateway.read_text(), re.M)[1]  # offline but for the proxy
    file = ROOT / "cache/offline-net.yaml"
    file.write_text((ROOT / "compose/offline-net.yaml.in").read_text().replace("@NET@", net))
    return [*TIMES, *size, "--extra-docker-compose", str(file), "--allow-agent-host", proxy_ip]


def main(argv):
    if argv[:1] == ["prepare"]:
        got = prepare()
        print(f"{SWE} at {got}")
        return got != SWE_PIN
    if argv[:1] == ["images"]:
        for task in tasks(ROOT, "swe") if argv[1:] == ["all"] else argv[1:] or tasks(ROOT, "sample"):
            image = tomllib.loads((SWE / "tasks" / task / "task.toml").read_text())["environment"]["docker_image"]
            subprocess.run(["docker", "pull", "-q", image], check=True)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
