#!/usr/bin/env python3
"""Score Harbor jobs by the rules in prompts/06-score.md.

  scripts/score.py JOB_DIR [JOB_DIR ...] [--ref JOB] [--tasks FILE] [--invalid FILE] [--json]

- A trial with a verifier reward is scored: 1 when the reward is 1, else 0 (an agent timeout
  whose verifier passed is a pass). An AgentTimeoutError with no reward is a scored 0. Any other
  trial with no reward is an infrastructure gap and is left out. So is a zero reward from a
  verifier that failed to download its own tools and never ran a test. On a release check's tasks a
  verifier that ran and left no reward is a scored 0.
- Task score = mean of its scored attempts. Benchmark mean = mean of task scores, each task equal.
- --tasks FILE: the cell's task list (one name per line, # comments). A job is ranked only when
  every task on it has a scored attempt and no trial is unfinished. Other tasks are ignored.
- --invalid FILE: trial names (one per line) dropped as invalid, e.g. a flagged read of the tests.
- Reliability: tasks with 3 or more scored attempts on the job's most common agent version.
- Tokens: jobs/proxy/<job>.jsonl from the metering proxy when it exists, else Harbor's own counts.
  Calls of attempts that Harbor discarded and retried are listed apart from the totals.
- --ref JOB: paired bootstrap over the shared tasks of every other job against JOB; "tie" when
  the 95% interval of the difference covers 0 (the board's rule). No verdict across CPU policies.
"""
import argparse
import json
import random
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path


def _ts(s):
    return datetime.fromisoformat(s).timestamp()


def cpu_policy(environment):
    """Harbor's CPU setting: "auto" keeps the task's limit, "ignore" gives it the whole host."""
    policy, cpus = environment.get("cpu_enforcement_policy") or "auto", environment.get("override_cpus")
    return policy if cpus is None else f"{policy}, {cpus} CPUs"


# SWE-bench Multilingual's test.sh runs the task's build and tests and then a Python program, parser.py, that reads their output. bash traces it, so
# one line says where that program starts. Behind it stands only what uv and the program say, and then the trace of what test.sh does last.
START = re.compile(r"^\+ (uv run|python3?) parser\.py\n", re.M)
LAST = r"\+ \w+=[1-9]\d*\n(?:\+ .*\n+)+"
NO_UV = re.compile(r"^ERROR: .*\buv\b.*\n(?:\+ tee .*\n)?" + LAST + r"\Z", re.M)
PROGRESS = re.compile(r"(?: ?(?:Downloading|Downloaded|Building|Built|Installed) .*\n|warning: .*\n|/.*Warning: .*\n|  .*\n)*")
FAILURE = re.compile(r"^(?:Traceback \(|error: |  × )", re.M)
DOWNLOAD = re.compile(r"(?:error: |  × )(?:Failed to (?:fetch|download)|Request failed)")
NETWORK = re.compile(r"error sending request|request or response body|error decoding response|HTTP status|network timeout|timed out|dns error|connection (?:closed|reset)", re.I)
IMPORTING = re.compile(r'Traceback \(most recent call last\):\n  File "[^"\n]*/parser\.py", line \d+, in <module>\n    (?:from|import) ')
LIBRARY = re.compile(r"<frozen .*>|/.*/(?:site-packages|lib/python3\.\d+)/.*|.*/parser\.py")
AT_ROOT = re.compile(r"""['"(]/[^/'"()]+\.py\b""")  # test.sh starts the program in /, so a file that the agent left there can stand in for a module
SETUP_FAILURE = re.compile(r"curl: \(\d+\)|failed to download|Could not resolve host|Temporary failure|Failed to fetch")


# A grader that Harbor started and that left no verdict: Harbor's own names, in result.json, or in trial.log when the agent's timeout came first.
GAVE_UP = re.compile(r"\b(?:VerifierTimeoutError|RewardFileNotFoundError|RewardFileEmptyError|VerifierOutputParseError)\b")
TB4 = {x for x in (Path(__file__).resolve().parents[1] / "tasks/release-terminal-bench-4.1.txt").read_text().splitlines() if x and x[0] != "#"}


def dataset(name):
    """"tb4" or "ml" for a task of a release check, by its name in Harbor's result. None for any other."""
    return "tb4" if name.removeprefix("terminal-bench/") in TB4 else "ml" if re.fullmatch(r"(?:[\w-]+/)?[\w.-]+__[\w.-]+-\d+", name) else None


def swebench_never_graded(log):
    """Whether SWE-bench's grading program ended before it began to grade: uv is missing, a download of uv's failed, or an import did. The agent's code
    prints into the same log, so only what stands behind the program's start counts, all of it has to be known, and any doubt means that it did grade."""
    log += "\n"
    starts = list(START.finditer(log))
    if not starts:
        return bool(NO_UV.search(log))
    end = re.compile(r"(.*?)^" + LAST, re.M | re.S).fullmatch(log, starts[0].end())
    if len(starts) > 1 or not end:  # the agent's code printed such a line, or something after the end
        return False
    said = re.sub(r"^\+ tee .*\n", "", end[1], flags=re.M)
    first = FAILURE.search(said)
    if not first or not PROGRESS.fullmatch(said, 0, first.start()):
        return False
    why = said[first.start():]
    if DOWNLOAD.match(why):
        return "Traceback" not in why and bool(NETWORK.search(why))
    last = why[why.rfind("Traceback ("):]  # the others are what it was raised from
    if not IMPORTING.match(last):
        return False
    if starts[0][1] != "uv run":  # without uv it runs on the image's Python, whose packages the agent can change
        return last.endswith("\nModuleNotFoundError: No module named 'swebench'\n")
    files = re.findall(r'^ +File "([^"\n]*)"', why, re.M)
    return any("/site-packages/" in f for f in files) and all(map(LIBRARY.fullmatch, files)) and not AT_ROOT.search(why)


def verifier_never_ran(trial_dir):
    """test.sh writes reward 0 even when its test runner could not be downloaded. Every Terminal-Bench 2.1 task in the pin
    asks pytest for ctrf.json, so a download error with no report means nothing was graded. DeepSWE's graders write no
    such report, so there the same words in the output prove nothing, and a verdict stands. It does on Terminal-Bench 4.1 too: its graders come
    with all they need, some write no report, and they print what the agent's files say. SWE-bench's: see above."""
    name, out = json.loads((trial_dir / "result.json").read_text()).get("task_name") or "", trial_dir / "verifier/test-stdout.txt"
    if name.startswith("datacurve/") or dataset(name) == "tb4":
        return False
    if dataset(name) == "ml":
        return out.exists() and swebench_never_graded(out.read_text(errors="replace"))
    return (not (trial_dir / "verifier/ctrf.json").exists() and out.exists()
            and bool(SETUP_FAILURE.search(out.read_text(errors="replace"))))


def grader_gave_up(trial_dir):
    """Whether a release check's grader ran and left no verdict. What the agent wrote can do that, by never ending for example, so it is not solved."""
    data, log = json.loads((trial_dir / "result.json").read_text()), trial_dir / "trial.log"
    exc = (data.get("exception_info") or {}).get("exception_type") or ""
    return bool(dataset(data.get("task_name") or "") and GAVE_UP.search(exc + "\n" + (log.read_text(errors="replace") if log.exists() else "")))


class Job:
    def __init__(self, name):
        self.name = name
        self.attempts = defaultdict(list)  # task -> [(score, version)]
        self.unscored = defaultdict(list)  # task -> [reason]
        self.exceptions = Counter()
        self.versions = Counter()
        self.agent = ""
        self.harbor_tokens = [0, 0, 0]
        self.proxy_rows = None
        self.discarded_rows = []  # calls of attempts Harbor deleted before a retry
        self.late = {}  # trial -> calls started after its agent phase ended
        self.cpu = set()
        self.unfinished = 0
        self.t0, self.t1 = None, None

    def task_scores(self):
        return {t: sum(s for s, _ in a) / len(a) for t, a in self.attempts.items()}

    def gaps(self, tasks=()):
        return [t for t in dict.fromkeys([*self.unscored, *tasks]) if t not in self.attempts]

    def keep(self, tasks):
        """Drop attempts on tasks outside the list, so every job is averaged over the same tasks."""
        extra = sorted((set(self.attempts) | set(self.unscored)) - set(tasks))
        for t in extra:
            self.attempts.pop(t, None)
            self.unscored.pop(t, None)
        return extra

    def mean(self, tasks=None):
        ts = self.task_scores()
        keys = [t for t in (tasks or ts) if t in ts]
        return sum(ts[t] for t in keys) / len(keys) if keys else None

    def ranked(self, tasks):
        return not self.unfinished and all(t in self.attempts for t in tasks)

    def reliability(self):
        pin = self.versions.most_common(1)[0][0] if self.versions else None
        per = [[s for s, v in a if v == pin] for a in self.attempts.values()]
        per = [p for p in per if len(p) >= 3]
        if not per:
            return {"tasks": 0, "mean": None, "all": None, "any": None, "version": pin}
        return {"tasks": len(per), "version": pin,
                "mean": sum(sum(p) / len(p) for p in per) / len(per),
                "all": sum(all(p) for p in per) / len(per),
                "any": sum(any(p) for p in per) / len(per)}

    def tokens(self):
        if self.proxy_rows is not None:
            r = self.proxy_rows
            cached = [x.get("cached_tokens", 0) for x in r]
            return {"prompt": sum(x.get("prompt_tokens") or 0 for x in r),
                    "completion": sum(x.get("completion_tokens") or 0 for x in r),
                    "cached": None if None in cached else sum(cached), "source": "proxy"}
        p, c, k = self.harbor_tokens
        return {"prompt": p, "completion": c, "cached": k, "source": "harbor"}

    def model_s(self):
        if not self.proxy_rows or any(row.get("model_s") is None for row in self.proxy_rows):
            return None
        return round(sum(row["model_s"] for row in self.proxy_rows), 3)

    def wall_s(self):
        return round(self.t1 - self.t0) if self.t0 is not None else None


def load_job(path, invalid=(), proxy_dir=None):
    path = Path(path)
    job = Job(path.name)
    log = Path(proxy_dir) / f"{job.name}.jsonl" if proxy_dir else None
    if log and log.exists():
        job.proxy_rows = [json.loads(x) for x in log.read_text().splitlines() if x.strip()]
    # Serial Harbor trials share one log. Match request starts to agent execution.
    metered = proxy_dir is not None and "-glimmer-" in job.name
    # A cut reply that streamed tokens was served: the harness or its deadline ended it.
    replies = [row for row in job.proxy_rows or []
               if row.get("status") == 200 and (not row.get("cut") or row.get("completion_tokens"))]
    windows = []
    for f in sorted(path.glob("*/result.json")):
        r = json.loads(f.read_text())
        trial = r.get("trial_name") or f.parent.name
        task = r.get("task_name") or trial.split("__")[0]
        task = task.removeprefix("terminal-bench/").removeprefix("datacurve/")
        info = r.get("agent_info") or {}
        job.agent = job.agent or info.get("name", "")
        environment = (r.get("config") or {}).get("environment")
        if environment is not None:
            job.cpu.add(cpu_policy(environment))
        span = [_ts(r[k]) if r.get(k) else None for k in ("started_at", "finished_at")]
        windows.append(span)
        exc = (r.get("exception_info") or {}).get("exception_type")
        if exc:
            job.exceptions[exc] += 1
        reward = ((r.get("verifier_result") or {}).get("rewards") or {}).get("reward")
        execution = r.get("agent_execution") or {}
        start, end = execution.get("started_at"), execution.get("finished_at")
        if end and span[1]:
            late = sum(_ts(end) < row["t0"] <= span[1] for row in job.proxy_rows or [] if "t0" in row)
            if late:
                job.late[trial] = late
        if reward is None and grader_gave_up(f.parent):
            reward = 0
        if trial in invalid:
            job.unscored[task].append("invalid")
            continue
        answered = bool(replies)
        if metered and start and end:
            lo, hi = _ts(start), _ts(end)
            answered = any(lo <= row["t0"] <= hi for row in replies if "t0" in row)
        no_reply = (metered or job.proxy_rows is not None) and not answered
        if no_reply and (reward is not None or exc == "AgentTimeoutError"):
            job.unscored[task].append("no complete proxy response")
            job.exceptions["ProxyUnavailable"] += 1
            continue
        if reward is not None and reward < 1 and verifier_never_ran(f.parent):
            job.unscored[task].append("verifier did not run")
            job.exceptions["VerifierSetupFailed"] += 1
            continue
        if reward is not None:
            s = 1 if reward >= 1 else 0
        elif exc == "AgentTimeoutError":
            s = 0
        else:
            job.unscored[task].append(exc or "no verdict")
            continue
        version = info.get("version")
        job.versions[version] += 1
        job.attempts[task].append((s, version))
        ar = r.get("agent_result") or {}
        job.harbor_tokens[0] += ar.get("n_input_tokens") or 0
        job.harbor_tokens[1] += ar.get("n_output_tokens") or 0
        job.harbor_tokens[2] += ar.get("n_cache_tokens") or 0
        if r.get("started_at") and r.get("finished_at"):
            a, b = _ts(r["started_at"]), _ts(r["finished_at"])
            job.t0 = a if job.t0 is None else min(job.t0, a)
            job.t1 = b if job.t1 is None else max(job.t1, b)
    if job.proxy_rows and windows and all(None not in w for w in windows):
        # Calls after the last finished trial may belong to one still running.
        done = max(b for _, b in windows)
        job.discarded_rows = [row for row in job.proxy_rows if "t0" in row and row["t0"] <= done
                              and not any(a <= row["t0"] <= b for a, b in windows)]
        dropped = set(map(id, job.discarded_rows))
        job.proxy_rows = [row for row in job.proxy_rows if id(row) not in dropped]
    if (path / "result.json").exists():
        total = json.loads((path / "result.json").read_text()).get("n_total_trials") or 0
        job.unfinished = max(0, total - len(windows))
    return job


def paired_bootstrap(a, b, n=10000, seed=0):
    """a, b: task -> score on the same tasks. Difference a - b with a 95% bootstrap interval over tasks."""
    tasks = sorted(set(a) & set(b))
    if not tasks:
        return None
    d = [a[t] - b[t] for t in tasks]
    diff = sum(d) / len(d)
    rng = random.Random(seed)
    means = sorted(sum(rng.choice(d) for _ in d) / len(d) for _ in range(n))
    lo, hi = means[int(0.025 * n)], means[int(0.975 * n) - 1]
    verdict = "tie" if lo <= 0 <= hi else ("ahead" if diff > 0 else "behind")
    return {"tasks": len(tasks), "diff": diff, "lo": lo, "hi": hi, "verdict": verdict}


def read_list(path):
    return [x.strip() for x in Path(path).read_text().splitlines() if x.strip() and not x.startswith("#")]


def cpu_warning(jobs):
    if len(set().union(*(j.cpu for j in jobs))) < 2:
        return ""
    return "CPU policy differs, do not attribute differences to the harness: " + "; ".join(
        f"{j.name} {'/'.join(sorted(j.cpu)) or 'unknown'}" for j in jobs)


def pct(x):
    return "-" if x is None else f"{100 * x:.1f}"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("jobs", nargs="+")
    ap.add_argument("--ref")
    ap.add_argument("--tasks")
    ap.add_argument("--invalid")
    ap.add_argument("--json", action="store_true")
    o = ap.parse_args(argv)
    for path in o.jobs:
        if not Path(path).is_dir():
            ap.error(f"missing job directory: {path}")
    if o.ref and Path(o.ref).name not in {Path(p).name for p in o.jobs}:
        ap.error("--ref must be one of the supplied jobs")
    invalid = set(read_list(o.invalid)) if o.invalid else set()
    tasks = read_list(o.tasks) if o.tasks else None
    jobs = [load_job(p, invalid, Path(p).resolve().parent / "proxy") for p in o.jobs]
    ignored = {j.name: j.keep(tasks) for j in jobs} if tasks else {}
    shared = sorted(set.intersection(*(set(j.task_scores()) for j in jobs)))
    out = []
    for j in jobs:
        row = {"job": j.name, "agent": j.agent, "versions": dict(j.versions), "tasks_scored": len(j.attempts),
               "gaps": sorted(j.gaps(tasks or ())), "unfinished": j.unfinished, "cpu": sorted(j.cpu),
               "mean": j.mean(), "shared_mean": j.mean(shared) if shared else None,
               "ranked": j.ranked(tasks) if tasks else None, "reliability": j.reliability(),
               "requests": len(j.proxy_rows or []), "model_s": j.model_s(),
               "tokens": j.tokens(), "wall_s": j.wall_s(), "exceptions": dict(j.exceptions),
               "calls_after_agent": j.late,
               "discarded": {"requests": len(j.discarded_rows),
                             "completion": sum(x.get("completion_tokens") or 0 for x in j.discarded_rows)}}
        if o.ref and j.name != Path(o.ref).name:
            ref = next(x for x in jobs if x.name == Path(o.ref).name)
            row["vs_ref"] = paired_bootstrap(j.task_scores(), ref.task_scores())
            if row["vs_ref"] and j.cpu | ref.cpu and (j.cpu != ref.cpu or len(j.cpu) > 1):
                row["vs_ref"]["verdict"] = "not comparable (CPU policy)"
        out.append(row)
    if o.json:
        json.dump({"shared_tasks": shared, "jobs": out}, sys.stdout, indent=1)
        print()
        return 0
    print(f"shared tasks: {len(shared)}")
    print("| Job | Agent | Scored tasks | Gaps | Mean % | Shared mean % | Ranked | Rel. tasks | All 3 % | Any % "
          "| Prompt tok | Completion tok | Tok source | Requests | Model s | Wall s | vs ref |")
    print("|" + " --- |" * 17)
    for r in out:
        rel, tok, v = r["reliability"], r["tokens"], r.get("vs_ref")
        vs = f"{100 * v['diff']:+.1f} [{100 * v['lo']:+.1f}, {100 * v['hi']:+.1f}] {v['verdict']}" if v else "-"
        print(f"| {r['job']} | {r['agent']} | {r['tasks_scored']} | {len(r['gaps'])} | {pct(r['mean'])} "
              f"| {pct(r['shared_mean'])} | {'-' if r['ranked'] is None else r['ranked']} | {rel['tasks']} "
              f"| {pct(rel['all'])} | {pct(rel['any'])} | {tok['prompt']} | {tok['completion']} | {tok['source']} "
              f"| {r['requests']} | {r['model_s']} | {r['wall_s']} | {vs} |")
    for r in out:
        if r["exceptions"] or r["gaps"]:
            print(f"{r['job']}: exceptions {r['exceptions']}; gaps {r['gaps']}")
        if r["unfinished"]:
            print(f"{r['job']}: {r['unfinished']} trials unfinished, scores are partial")
        if ignored.get(r["job"]):
            print(f"{r['job']}: scores ignore tasks outside the list {ignored[r['job']]}, totals include their calls")
        if r["discarded"]["requests"]:
            print(f"{r['job']}: totals exclude {r['discarded']['requests']} calls of discarded attempts")
        if r["calls_after_agent"]:
            print(f"{r['job']}: calls after the agent phase ended {r['calls_after_agent']}. "
                  "Review under PROTOCOL.md, drop with --invalid")
    if warning := cpu_warning(jobs):
        print(warning)
    return 0


if __name__ == "__main__":
    sys.exit(main())
