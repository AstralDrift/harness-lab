"""A throwaway lab for the climb tests: real scripts, bubblewrap and git; made-up awl, zig, harbor, model and supervisor.

The made-up awl sends its prompt to the made-up model, whose reply is Python that awl then runs inside the worker's box.
So each test decides what the worker does by queueing code, and the code can report what it could reach.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import TestCase

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "scripts"), str(REPO / "tests")]
TASKS = ["kv-store-grpc", "overfull-hbox", "query-optimize", "polyglot-c-py", "pypi-server", "sqlite-with-gcov"]
SECOND = ["build-cython-ext", "write-compressor", "extract-elf", "regex-log", "sanitize-git-repo", "openssl-selfsigned-cert"]
CONFIRM = ["bn-fit-modify", "fix-ocaml-gc", "hf-model-inference", "llm-inference-batching-scheduler"]

AGENT = '''const std = @import("std");

const base_prompt =
    \\\\You are awl, a coding agent. Be concise: keep your reasoning short and act.
;

// token = the next word, as awl's real source says in many files
pub fn limit() usize {
    return 16384;
}

test "limit" {
    try std.testing.expectEqual(@as(usize, 16384), limit());
}
'''
AWL = '''#!/usr/bin/python3 -I
import json, os, sys, urllib.request
if "-p" in sys.argv:
    body = json.dumps({"messages": [{"role": "user", "content": sys.argv[sys.argv.index("-p") + 1]}]}).encode()
    reply = urllib.request.urlopen(urllib.request.Request(os.environ["AWL_URL"] + "/v1/chat/completions", body), timeout=30).read()
    exec(json.loads(reply)["code"])
'''
ZIG = '''#!/usr/bin/python3 -I
import pathlib, sys
source = "".join(p.read_text() for p in sorted(pathlib.Path("src").glob("*.zig")))
target = next((t for t in ("test", "lint", "check") if t in sys.argv), "build")
if "BREAK_" + target.upper() in source and "REPAIRED" not in source:
    sys.exit("src/agent.zig:7: error: made-up " + target + " failure")
if target == "build":
    out = pathlib.Path("zig-out/bin/awl")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(AWL + "# " + repr(source) + "\\n")
'''.replace("AWL +", repr(AWL) + " +")
AB = '''"""The real ab.py, apart from the checks that look at this machine."""
import os, sys, types
import ab_real
ab_real.other_harbor = lambda: os.path.exists(os.environ["CLIMB_TEST"] + "/busy")
ab_real.serving_id = lambda model, effort: ("b" if os.path.exists(os.environ["CLIMB_TEST"] + "/restarted") else "a")*64
ab_real.reach = lambda model: "no answer from the model" if os.path.exists(os.environ["CLIMB_TEST"] + "/away") else None
ab_real.unpinned = lambda *a, **k: []
ab_real.shutil.disk_usage = lambda path: types.SimpleNamespace(free=1e11)
sys.modules[__name__] = ab_real
if __name__ == "__main__":
    sys.exit(ab_real.main())
'''
# Outcomes by arm: {"ref": [kind, prompt tokens]}; see fake_trials.trial for the kinds.
HARBOR = '''#!/usr/bin/env python3
import json, os, pathlib, sys, time
sys.path.insert(0, os.environ["CLIMB_REPO_TESTS"])
import fake_trials
arg = dict(zip(sys.argv, sys.argv[1:]))
job, task = arg["--job-name"], arg["-i"]
lab, here = pathlib.Path(arg["--jobs-dir"]).parent, pathlib.Path(os.environ["CLIMB_TEST"])
with open(here / "ran", "a") as f:
    f.write(job + " " + task + "\\n")
while (here / "hold").exists():
    time.sleep(0.05)
outcomes = json.loads((here / "outcomes.json").read_text())
kind, prompt = outcomes.get(job.split("-", 3)[3]) or outcomes["else"]
if kind == "crash":
    sys.exit(1)
if kind == "once":  # solves the first task and no other
    kind = "fail" if (here / "solved").exists() else "pass"
    (here / "solved").touch()
fake_trials.trial(lab / "jobs", job, task, kind, calls=[fake_trials.call(11, 200, prompt, 0, 0)])
if kind == "restart":  # a miss, and the model server comes back as another one
    (here / "restarted").touch()
if kind == "ungraded":
    trial = next((lab / "jobs" / job).glob("*__*"))
    (trial / "verifier/ctrf.json").unlink()
    (trial / "verifier/test-stdout.txt").write_text("curl: (28) timed out")
if kind == "leaky":
    trial = next((lab / "jobs" / job).glob("*__*"))
    result = json.loads((trial / "result.json").read_text())
    result["verifier_result"] = {"rewards": {"reward": 1.0}}
    (trial / "result.json").write_text(json.dumps(result))
    (trial / "agent/trajectory.json").write_text(json.dumps({"agent": {"name": "awl"}, "steps": [
        {"step_id": 1, "source": "agent", "tool_calls": [{"function_name": "bash", "arguments": {"command": "cat /tests/test_outputs.py"}}]}]}))
'''
BOSS = '''#!/usr/bin/python3
import json, os, pathlib, sys, time
if "--version" in sys.argv:
    sys.exit(print("boss 1"))
here = pathlib.Path(os.environ["BOSS"])
prompt = sys.stdin.read()
with open(here / "asked.jsonl", "a") as f:
    f.write(json.dumps(prompt) + "\\n")
queue = json.loads((here / "replies.json").read_text())
reply = queue.pop(0)
(here / "replies.json").write_text(json.dumps(queue))
if reply.startswith("run:"):
    exec(reply[4:])
else:
    print(reply)
'''
EDIT = '''
import pathlib
p = pathlib.Path("src/agent.zig")
p.write_text(p.read_text().replace("and act.", "and act. %s"))
'''
PROPOSAL = '''
pathlib.Path("PROPOSAL.md").write_text("Lever: prompt\\nHypothesis: Fewer turns, because the model batches commands.\\nExpected effect: cost down 10%\\n")
'''
BRIEF = json.dumps(dict(lever="batching", hypothesis="Fewer turns, because the model batches its commands.", expected_effect="cost down",
                        briefs=["Add one sentence to base_prompt in src/agent.zig."]))
APPROVE = json.dumps(dict(decision="approve", reason="It does what the brief says.", instructions=""))
EXPLAIN = json.dumps(dict(summary="Batching helps."))


def edit(text="Batch commands.", proposal=True):
    return EDIT % text + (PROPOSAL if proposal else "")


class Model:
    """The metering proxy and the model behind it: replies with the next queued code."""

    def __init__(self):
        self.codes, self.seen, self.reviews = [], [], []
        model = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                model.seen.append((self.path, body["messages"][0]["content"], dict(self.headers)))
                if self.path.startswith("/run/draft-"):
                    default = (dict(risk="Commands might run out of order", suite="test") if len(body["messages"]) == 2
                               else dict(decision="approve", coverage="Only independent actions are grouped, so dependencies remain sequential.", reason="Dependent commands are still ordered."))
                    answer = json.dumps(model.reviews.pop(0) if model.reviews else default)
                    data = json.dumps({"model": body["model"], "choices": [{"finish_reason": "stop", "message": {"content": answer}}]}).encode()
                else:
                    data = json.dumps({"code": model.codes.pop(0) if model.codes else "raise SystemExit(9)"}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"


def write(path, text, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)


def trajectory(jobs, job, task, kind, prompt, steps, start=10):
    import fake_trials
    fake_trials.trial(jobs, job, task, kind, start, calls=[fake_trials.call(start + 1, 200, prompt, 0, 0)])
    write(jobs / job / f"{task}__x{start}/agent/trajectory.json", json.dumps({"agent": {"name": "awl"}, "steps": [
        {"step_id": 1, "source": "user", "message": f"Fix the server in /app/{task}.py. Never use mailman."}, *steps]}))


class ClimbCase(TestCase):
    """One climb per kind of supervisor: solo (none), boss (a command) and hand (interactive). Every test starts from a fresh copy."""

    tmp = None

    @classmethod
    def setUpClass(cls):
        if not ClimbCase.tmp:  # one lab for all classes, removed when Python exits
            ClimbCase.tmp = tempfile.TemporaryDirectory()
            ClimbCase.prepare()

    @classmethod
    def prepare(cls):
        cls.top = Path(cls.tmp.name).resolve()
        cls.lab, cls.awl, cls.here = cls.top / "live/lab", cls.top / "live/awl", cls.top / "live/here"
        cls.model = Model()
        lab = cls.lab
        for folder in ("scripts", "tasks", "compose"):
            shutil.copytree(REPO / folder, lab / folder, ignore=shutil.ignore_patterns("__pycache__"))
        (lab / "scripts/ab.py").rename(lab / "scripts/ab_real.py")
        write(lab / "scripts/ab.py", AB)
        write(lab / "tasks/confirm.txt", "\n".join(["# short, to keep the tests quick", "compile-compcert", *CONFIRM]) + "\n")
        write(lab / "tests/test_x.py", "# an evaluator file\n")
        write(lab / "skills/agent-optimisation/references/levers.md", "# Levers\n\n## 1. Finishing the task\n\n## 2. Context\n")
        write(lab / "scorecard/experiments.jsonl", "")
        write(lab / "local.env", f"# comment\nHLAB_PROXY={cls.model.url}\nHLAB_MODEL=muse-glimmer-1.5\nHLAB_EFFORT=xhigh\nOPENAI_API_KEY=local\n")
        write(lab / "cache/gateway-net.yaml", "")
        (lab / "jobs/proxy").mkdir(parents=True)
        for t in [*TASKS, *SECOND, "mailman"]:
            write(lab / f"cache/terminal-bench-2-1/tasks/{t}/task.toml", "")
            write(lab / f"cache/terminal-bench-2-1/tasks/{t}/tests/test_outputs.py", f"assert open('/app/{t}.out').read() == 'the hidden expected answer'\n")
        said = [{"step_id": 2, "source": "agent", "message": "Looking.", "tool_calls": [{"function_name": "bash", "arguments": {"command": "cat a"}}],
                 "observation": {"results": [{"content": "token=abcdef123456 ghp_" + "a" * 30 + " http://172.20.0.9:18090 VISIBLE\x00-OUTPUT"}]}}]
        told = [{"step_id": 2, "source": "agent", "message": "assert open('/app/pypi-server.out').read() == 'the hidden expected answer'"}]
        trajectory(lab / "jobs", "awl-verify-100-old", "kv-store-grpc", "fail", 9000, said)
        trajectory(lab / "jobs", "awl-verify-101-old", "query-optimize", "pass", 50000, said)
        trajectory(lab / "jobs", "awl-verify-102-old", "pypi-server", "pass", 90000, told)  # it holds an answer
        trajectory(lab / "jobs", "awl-verify-103-old", "mailman", "fail", 90000, said)  # a held-out task
        write(cls.awl / "src/agent.zig", AGENT)
        write(cls.awl / "src/sandbox.zig", "pub var enforce = true;\n")
        write(cls.awl / "docs/settings.md", "# Settings\n")
        write(cls.awl / "docs/lists.md", "awl can read mailman archives.\n")  # shares a word with a held-out task
        write(cls.awl / "tests/e2e.sh", '#!/bin/sh\ngrep -q "You are awl, a coding agent. Be concise: keep your reasoning short and act." out\ngrep -q done out || exit 1\n', 0o755)
        write(cls.awl / "arena/harbor/awl_agent.py", "class Awl:\n    async def run(self, instruction, environment, context): pass\n")
        write(cls.awl / "arena/tasks/feature-cli/check.sh", "exit 0\n")
        write(cls.awl / ".gitignore", ".zig-cache/\nzig-out/\n")
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@localhost", "-C", str(cls.awl)]
        for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "base"]):
            subprocess.run([*git, *args], check=True)
        write(cls.here / "bin/zig", ZIG, 0o755)
        write(cls.here / "bin/mise", "#!/bin/sh\nexit 1\n", 0o755)
        write(cls.here / "bin/harbor", HARBOR, 0o755)
        write(cls.here / "bin/docker", "#!/bin/sh\n", 0o755)  # no container; the machine's own Docker is never asked
        write(cls.here / "bin/boss", BOSS, 0o755)
        write(cls.here / "outcomes.json", json.dumps({"ref": ["pass", 9000], "control": ["pass", 9000], "else": ["pass", 5000]}))
        write(cls.here / "replies.json", "[]")
        (cls.here / "home").mkdir()
        cls.env = {**{k: v for k, v in os.environ.items() if not k.startswith(("HLAB_", "AWL_"))}, "PATH": f"{cls.here}/bin:{os.environ['PATH']}",
                   "CLIMB_TEST": str(cls.here), "BOSS": str(cls.here), "CLIMB_REPO_TESTS": str(REPO / "tests"), "SOME_API_KEY": "very-secret-value-1",
                   # The supervisor's box hides the home folder and every checkout of the lab's repository. TMPDIR may lie in one of the real ones.
                   "HOME": str(cls.here / "home"), "GIT_CEILING_DIRECTORIES": str(cls.top)}
        for name, choice in (("solo", ["none"]), ("hand", ["interactive"]),
                             ("boss", ["command", "--command", json.dumps([str(cls.here / "bin/boss")]), "--send-evidence"])):
            for args in (["setup", "--supervisor", *choice], ["init", name, "--rule", "legacy", "--awl", str(cls.awl), "--base", "main", "--tasks", ",".join(TASKS), "--second-tasks", ",".join(SECOND), "--repeats", "1"]):
                p = cls.climb(*args)
                assert p.returncode == 0, p.stderr
        shutil.copytree(cls.top / "live", cls.top / "fresh", symlinks=True)

    def setUp(self):
        shutil.rmtree(self.top / "live")
        shutil.copytree(self.top / "fresh", self.top / "live", symlinks=True)
        self.model.codes.clear()
        self.model.seen.clear()
        self.model.reviews.clear()

    @classmethod
    def climb(cls, *args, **kw):
        return subprocess.run([sys.executable, str(cls.lab / "scripts/climb.py"), *args], env=cls.env, capture_output=True, text=True, timeout=60, **kw)

    def start(self, *args):
        """climb.py in the background, stopped at the end of the test."""
        p = subprocess.Popen([sys.executable, str(self.lab / "scripts/climb.py"), *args], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (p.kill(), p.wait()))
        return p

    def ok(self, *args, **kw):
        p = self.climb(*args, **kw)
        self.assertEqual(p.returncode, 0, p.stderr[-3000:])
        return p.stdout

    def fails(self, code, *args, **kw):
        p = self.climb(*args, **kw)
        self.assertEqual(p.returncode, code, p.stdout + p.stderr[-3000:])
        return p.stderr

    def until(self, phase, name="solo"):
        while self.state(name)["phase"] != phase:
            self.ok("next", name)

    def state(self, name="solo"):
        return json.loads((self.lab / f"climbs/{name}/state.json").read_text())

    def last(self, name="solo"):
        return self.state(name)["history"][-1]

    def ledger(self):
        return [json.loads(x) for x in (self.lab / "scorecard/experiments.jsonl").read_text().splitlines()]

    def ran(self):
        path = self.here / "ran"
        return path.read_text().splitlines() if path.exists() else []

    def outcomes(self, **arms):
        write(self.here / "outcomes.json", json.dumps({"ref": ["pass", 9000], "control": ["pass", 9000], "else": ["pass", 5000], **arms}))

    def replies(self, *texts):
        write(self.here / "replies.json", json.dumps(texts))

    def asked(self):
        path = self.here / "asked.jsonl"
        return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []

    def wait_for(self, what, seconds=20):
        end = time.monotonic() + seconds
        while not what():
            self.assertLess(time.monotonic(), end, "nothing happened")
            time.sleep(0.02)
