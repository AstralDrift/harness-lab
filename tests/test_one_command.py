"""scripts/local-llm.sh from the command to the pages, in its modes. Harbor, Docker and awl are made up; the rest is real."""
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import board_setup
import ready
import record
import release_check
import web_filter
from test_ab import ADAPTER, Lab
from test_release_check import made_up

AB = '''"""The real ab.py, apart from the checks that look at this machine and its model server."""
import sys, types
sys.path.insert(0, {scripts!r})
import ab
ab.other_harbor = lambda: False
ab.reach = ab.answers = lambda model: None
ab.unpinned = lambda *a, **k: []
ab.shutil.disk_usage = lambda path: types.SimpleNamespace(free=1e11)
sys.exit(ab.main())
'''
DOCKER = '''#!/bin/sh
echo "$*" >>"${0%/*}/../docker.log"
case "$*" in
  "ps --format {{.Names}}") echo local-engine;;
  *"join .Args"*) echo "--temp 1.0 --top-p 0.95 --top-k 64 -ctk q8_0 --api-key sk-very-secret -m /models/UD-Q4_K_XL.gguf";;
  *IPAddress*) echo 127.0.0.1;;
  run*300) echo small;;
  "exec -i"*) cat "${0%/*}/../probe";;
  *Networks*) echo net;;
esac
'''
# The real web_filter.py with a list of its own, since the tests have no internet.
WEB = '''import sys
sys.path.insert(0, {scripts!r})
import web_filter
web_filter.fetched = lambda path, want, cache: ""
web_filter.constant = lambda source, name: ["code.test"] if name.endswith("_HOSTS") else ["bench"]
web_filter.LIST_SHA256 = web_filter.digest(web_filter.build("", "", web_filter.tasks()))
web_filter.socket.gethostbyname = lambda name: "93.184.216.34"
sys.exit(web_filter.main())
'''
GOOD = dict(page="refused", index=200, model=200, past="closed")
# A trial with every record that a real one leaves. awl fails its first task.
HARBOR = '''#!/usr/bin/env python3
import json, os, pathlib, sys
sys.path.insert(0, os.environ["TESTS"])
import fake_trials
arg = dict(zip(sys.argv, sys.argv[1:]))
job, task, jobs = arg["--job-name"], arg["-i"], pathlib.Path(arg["--jobs-dir"])
awl = arg["-a"] == "awl_board:Awl"
with open(jobs.parent / "ran.jsonl", "a") as f:
    f.write(json.dumps([job, task]) + "\\n")
calls = [dict(fake_trials.call(t), sent={}) for t in (11, 12)]
fake_trials.trial(jobs, job, task, "fail" if awl and job.endswith("-1-awl") else "pass", calls=calls)
trial = next((jobs / job).glob("*__*"))
if "HLAB_WEB" in os.environ:  # as the adapters do
    (pathlib.Path(os.environ["HLAB_WEB_OUT"]) / (job + ".jsonl")).write_text('{"filter": {}}\\n' + '{"why": "list"}\\n' * 2)
own = ["agent/awl.log", "agent/state/awl/sessions/s.jsonl"] if awl else ["agent/pi.txt", "agent/pi/sessions/s.jsonl"]
for f in ["lock.json", "trial.log", "verifier/reward.txt", "verifier/test-stdout.txt", *own]:
    (trial / f).parent.mkdir(parents=True, exist_ok=True)
    (trial / f).write_text("x")
(jobs / "bodies").mkdir(exist_ok=True)
reply = dict(content="done", reasoning="", tool_calls=[], finish="stop")
with open(jobs / "bodies" / (job + ".jsonl"), "a") as f:
    for c in calls:
        f.write(json.dumps(dict(t0=c["t0"], path="p", status=200, first_s=0.1, end_s=0.5, cut=False, error=None, reply=reply, same=0, messages=[dict(role="user", content="do it")], request={})) + "\\n")
'''


class OneCommand(Lab):
    def setUp(self):
        super().setUp()
        self.known = board_setup.read(board_setup.LISTS["wide20"])
        for t in ["x", "y", *self.known, *(f"n{i}" for i in range(66))]:
            folder = self.lab / "cache/terminal-bench-2-1/tasks" / t
            folder.mkdir(exist_ok=True)
            (folder / "task.toml").write_text("[environment]\ncpus = 1\nmemory_mb = 2048\n")
        awl = self.lab / "awl"
        (awl / "docs").mkdir()
        (awl / "docs/settings.md").write_text("| `AWL_RETRIES` | `5` | tries |\n")
        (awl / "arena/harbor/awl_agent.py").write_text(ADAPTER)
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@localhost", "-c", "commit.gpgsign=false", "-C", str(awl)]
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "awl"]):
            subprocess.run([*git, *args], check=True)
        commit = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        (self.lab / "build").write_text(f"#!/bin/sh\necho 'awl 9.9 ({commit[:7]})'\n")
        for name, text in (("bin/harbor", HARBOR), ("bin/docker", DOCKER), ("bin/pgrep", '#!/bin/sh\ntest -e "$LAB/harbor-alive"\n')):  # not the runs of other tests
            (self.lab / name).write_text(text)
            (self.lab / name).chmod(0o755)
        (self.lab / "build").chmod(0o755)
        (self.lab / "ab.py").write_text(AB.format(scripts=str(ROOT / "scripts")))
        (self.lab / "web.py").write_text(WEB.format(scripts=str(ROOT / "scripts")))
        (self.lab / "probe").write_text(json.dumps(GOOD))
        (self.lab / "webout").mkdir()
        web = web_filter.Server(("127.0.0.1", 0), ["code.test"], self.lab / "webout")
        threading.Thread(target=web.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)
        relay = record.server("http://127.0.0.1:9", self.lab, 0, "127.0.0.1")
        threading.Thread(target=relay.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(relay.server_close)
        self.addCleanup(relay.shutdown)
        (self.lab / "given.env").write_text("HLAB_PROXY=http://127.0.0.1:1\nHLAB_PROXY_IP=127.0.0.1\nHLAB_MODEL=muse-glimmer-1.5\nHLAB_CTX=262144\nHLAB_EFFORT=default\n")
        p = mock.patch.dict(os.environ, LAB=str(self.lab), AB=str(self.lab / "ab.py"), WEB=str(self.lab / "web.py"), HLAB_WEB_PORT=str(web.server_port), HLAB_ENV=str(self.lab / "given.env"), HLAB_PROXY_PORT=str(relay.server_port), no_proxy="127.0.0.1")
        p.start()
        self.addCleanup(p.stop)
        self.build = [str(self.lab / "build"), "HEAD"]

    def one(self, *args, code=0, **env):
        p = subprocess.run([str(ROOT / "scripts/local-llm.sh"), *args], env={**os.environ, **env}, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(p.returncode, code, p.stdout[-2000:] + p.stderr[-2000:])
        return p.stdout + p.stderr

    def written(self, name):
        return json.loads((self.lab / f"scorecard/filled/{name}.json").read_text())

    def test_no_docker_and_no_engine_are_said(self):
        docker = (self.lab / "bin/docker").read_text()
        (self.lab / "bin/docker").write_text("#!/bin/sh\necho 'Cannot connect to the Docker daemon at unix:///x. Is the docker daemon running?' >&2\nexit 1\n")
        said = self.one("shakedown", "down", *self.build, code=2)
        self.assertIn("runs in awl's sandbox" if ready.sandboxed() else "The Docker daemon does not answer: Cannot connect", said)
        self.assertNotIn("Docker daemon", self.one("shakedown", "down", *self.build, WRITE_ONLY="1"))  # which needs none
        (self.lab / "bin/docker").write_text(docker.replace("echo local-engine", ":").replace('*"join .Args"*)', '*"join .Args"*) exit 1;; x)'))
        self.assertIn("Is the model started?", self.one("shakedown", "down", *self.build, code=2))
        self.assertEqual(self.ran(), [])

    def test_the_20_tasks_and_then_pi_on_some_of_them(self):
        self.one("shakedown", "shake", *self.build)
        exp = self.written("shake")
        self.assertEqual((sorted(exp["tasks"]), exp["purpose"], [a["label"] for a in exp["arms"]], exp["first_job"]), (sorted(self.known), "shakedown", ["awl"], 1))
        self.assertIn("AWL_RETRIES 5", " ".join(exp["rules"]["text"]))
        self.assertEqual(len(self.ran()), 20)
        pages = self.lab / "jobs/pages/shake"
        self.assertTrue((pages / "report.md").read_text().startswith("**A shakedown, not a score."))
        self.assertIn("**A shakedown, not a score.", (pages / "scores.md").read_text())
        self.assertIn(f"Not solved: {exp['tasks'][0]}. No verdict: none.", (pages / "scores.md").read_text())
        engine = "model file UD-Q4_K_XL.gguf; speculative draft model none named; key-value cache types: keys q8_0, values not named, so the engine's default"
        self.assertIn(engine, " ".join(exp["rules"]["text"]))
        self.assertIn(f"- Here (shake): {engine}", (pages / "scores.md").read_text())
        for file in (pages / "server.txt", pages / "scores.md", pages / "report.md"):
            self.assertNotIn("very-secret", file.read_text())
        self.assertIn("goes on", self.one("shakedown", "shake", *self.build))
        docker = (self.lab / "bin/docker").read_text()
        (self.lab / "bin/docker").write_text(docker.replace("--temp 1.0", "--temp=1.0"))  # the same in other words
        self.assertIn("goes on", self.one("shakedown", "shake", *self.build))
        (self.lab / "bin/docker").write_text(docker.replace("-ctk q8_0", "-ctk f16"))
        self.assertIn("other settings than the rules of this experiment name", self.one("shakedown", "shake", *self.build, code=2))
        (self.lab / "bin/docker").write_text(docker)
        self.assertEqual(len(self.ran()), 20)

        picked = exp["tasks"][:2]
        (self.lab / "failed.txt").write_text("\n".join(picked) + "\n")
        self.one("causes", "why", str(self.lab / "failed.txt"), "shake")
        exp = self.written("why")
        self.assertEqual((sorted(exp["tasks"]), exp["purpose"], exp["arms"], exp["first_job"]), (sorted(picked), "causes", [dict(label="pi", agent="pi-board", env={})], 21))
        self.assertTrue((self.lab / "jobs/pages/why/report.md").read_text().startswith("**For finding causes, not a score."))
        side = self.lab / "jobs/pages/side/shake-why"
        self.assertEqual(sorted(p.name for p in side.iterdir()), sorted(f"{t}.md" for t in picked))
        text = (side / f"{picked[0]}.md").read_text()
        self.assertIn("## awl (shake), not solved", text)
        self.assertIn("## pi (why), solved", text)
        self.assertEqual(len(self.ran()), 22)

        (self.lab / "failed.txt").write_text("x\n")
        self.assertIn("shake has no verdict on x", self.one("causes", "more", str(self.lab / "failed.txt"), "shake", code=2))
        (self.lab / "failed.txt").write_text(picked[0] + "\n")
        self.assertIn("why.json exists with other tasks", self.one("causes", "why", str(self.lab / "failed.txt"), "shake", code=2))

    def test_all_88_alone_or_paired(self):
        for name, args, arms, jobs in (("alone", self.build, ["awl"], "1 to 88"), ("pi", ["--harness", "pi"], ["pi"], "89 to 176"), ("both", [*self.build, "--harness", "awl", "pi"], ["awl", "pi"], "177 to 352")):
            text = self.one("full", name, *args, WRITE_ONLY="1")
            self.assertIn(f"jobs {jobs}", text)
            exp = self.written(name)
            self.assertEqual((len(exp["tasks"]), len(set(exp["tasks"])), [a["label"] for a in exp["arms"]], "purpose" in exp), (88, 88, arms, False))
            self.assertIn("- Setup: the public local model board's", text)
        self.assertIn("job numbers 80 to 88 belong to the experiment alone; job numbers 89 to 167 belong to the experiment pi. Take other numbers",
                      self.one("full", "late", *self.build, "--first-job", "80", WRITE_ONLY="1", code=2))
        self.assertFalse((self.lab / "scorecard/filled/late.json").exists())
        self.assertEqual(self.ran(), [])
        (self.lab / "jobs/stop-both").touch()
        self.assertIn("stopped between two tasks", self.one("full", "both", *self.build, "--harness", "awl", "pi", code=1))

    def test_a_full_run_has_the_web_filter_and_no_other_has(self):
        self.one("full", "f", *self.build, STOP_AFTER="2", code=1)
        rule = web_filter.ruled(self.written("f"))
        self.assertIn(web_filter.REVISION, rule)
        self.assertEqual(len(self.ran()), 2)
        log = (self.lab / "docker.log").read_text()
        self.assertIn("web-filter.json:/list.json:ro", log)
        self.assertIn("rm -f hlab-proxy-public-web", log)
        said = json.loads((self.lab / "jobs/pages/f/records.json").read_text())
        self.assertEqual((said["refused"], [k for k in said["sha256"] if "web" in k]), ({f"awl-verify-{i}-awl": 2 for i in (1, 2)}, [f"jobs/web/awl-verify-{i}-awl.jsonl" for i in (1, 2)]))
        self.assertIn("goes on", self.one("full", "f", *self.build, STOP_AFTER="2", code=1))
        (self.lab / "jobs/web/awl-verify-2-awl.jsonl").unlink()  # a trial of `ab.py run` by itself, without the filter
        self.assertIn("no record that the web filter was on in awl-verify-2-awl", self.one("full", "f", *self.build, STOP_AFTER="2", code=1))
        (self.lab / "docker.log").unlink()
        self.one("shakedown", "s", *self.build, STOP_AFTER="1", code=1, HLAB_WEB="http://10.0.0.8:1", HLAB_WEB_OUT=str(self.lab))  # left in the shell
        self.assertEqual(list(self.lab.glob("awl-verify-*.jsonl")), [])
        self.assertNotIn("-web", (self.lab / "docker.log").read_text())
        self.assertIsNone(web_filter.ruled(self.written("s")))
        self.assertNotIn("refused", json.loads((self.lab / "jobs/pages/s/records.json").read_text()))

    def test_a_full_run_does_not_start_when_the_filter_fails(self):
        for key, got, why in (("page", 200, "terminal-bench-2-1 was not refused"), ("index", "URLError: x", "https://pypi.org/simple/pip/ was not reached"),
                              ("model", 502, "the model's address was not reached"), ("past", "reached", "a host was reached past the filter")):
            (self.lab / "probe").write_text(json.dumps({**GOOD, key: got}))
            said = self.one("full", "f", *self.build, code=2)
            self.assertIn(why, said)
            self.assertIn("so the run does not start", said)
        self.assertIn("rm -f hlab-proxy-public-web", (self.lab / "docker.log").read_text())
        (self.lab / "probe").write_text("")
        self.assertIn("the small container gave no answer", self.one("full", "f", *self.build, code=2))
        self.assertEqual(self.ran(), [])

    def test_an_attempt_that_failed_before_its_agent_began_is_no_missing_record(self):
        harbor = self.lab / "bin/harbor"
        harbor.write_text(harbor.read_text().replace('"fail" if awl and', '"noverdict" if job.endswith("-1-awl") else "fail" if awl and').replace('if "HLAB_WEB" in os.environ:', 'if not job.endswith("-1-awl"):'))
        said = self.one("full", "f", *self.build, STOP_AFTER="1", code=1)
        self.assertEqual([job for job, _ in self.ran()], ["awl-verify-1-awl", "awl-verify-1-awl-again"])
        self.assertNotIn("no record that the web filter", said)
        self.assertEqual(json.loads((self.lab / "jobs/pages/f/records.json").read_text())["refused"], {"awl-verify-1-awl": None, "awl-verify-1-awl-again": 2})

    def test_an_experiment_from_before_the_filter_does_not_go_on_with_it(self):
        self.one("full", "f", *self.build, WRITE_ONLY="1")
        file, exp = self.lab / "scorecard/filled/f.json", self.written("f")
        exp["rules"]["text"] = [x for x in exp["rules"]["text"] if not x.startswith(web_filter.RULE)]
        file.write_text(json.dumps(exp))
        self.assertIn("f.json was written with no web filter", self.one("full", "f", *self.build, code=2))
        self.assertEqual(self.ran(), [])

    def test_deepswe(self):
        swe = self.lab / "swe"
        self.assertIn("found 88 Terminal-Bench and 0 DeepSWE tasks", self.one("deepswe", "none", *self.build, HLAB_SWE=str(swe), WRITE_ONLY="1", code=2))
        for t in [f"s{i}" for i in range(105)] + board_setup.read(board_setup.LISTS["sample"]):
            (swe / "tasks" / t).mkdir(parents=True)
            (swe / "tasks" / t / "task.toml").write_text("")
        for name, mode, count, purpose in (("few", "sample", 8, "shakedown"), ("all", "deepswe", 113, None)):
            self.assertIn("- Setup: the public local model board's", self.one(mode, name, *self.build, HLAB_SWE=str(swe), WRITE_ONLY="1"))
            exp = self.written(name)
            self.assertEqual((len(set(exp["tasks"])), exp.get("purpose"), [a["label"] for a in exp["arms"]]), (count, purpose, ["awl"]))
        self.assertEqual(self.ran(), [])

    def test_a_run_ends_by_itself_after_some_tasks_and_goes_on(self):
        swe = self.lab / "swe"
        for t in [f"s{i}" for i in range(105)] + board_setup.read(board_setup.LISTS["sample"]):
            (swe / "tasks" / t).mkdir(parents=True)
            (swe / "tasks" / t / "task.toml").write_text("[environment]\ncpus = 1\n")
        subprocess.run(["git", "init", "-q", str(swe)], check=True)
        (self.lab / "cache/gateway-net.yaml").write_text("networks:\n  gw:\n    name: net\n")
        (self.lab / "ab.py").write_text((self.lab / "ab.py").read_text().replace("sys.exit(", "ab.board_setup.unpinned = lambda names: []\nsys.exit("))
        go = lambda code=1, **env: self.one("deepswe", "all", *self.build, HLAB_SWE=str(swe), code=code, **env)
        self.assertIn("stopped between two tasks because of STOP_AFTER: 2 are finished; run again without it to go on", go(STOP_AFTER="2"))
        self.assertEqual(len(self.ran()), 2)
        self.assertIn("solved 1 of 2 finished of 113 planned", (self.lab / "jobs/pages/all/scores.md").read_text())
        go(STOP_AFTER="2")  # the same number again: nothing more runs
        self.assertEqual(len(self.ran()), 2)
        self.assertIn("5 are finished", go(STOP_AFTER="5"))
        self.assertEqual(len(self.ran()), 5)
        self.assertIn("STOP_AFTER is a number of tasks", go(STOP_AFTER="two"))
        (self.lab / "bin/harbor").write_text(HARBOR.replace("awl = arg", "(jobs / 'stop-all').touch() if job.endswith('-7-awl') else None\nawl = arg"))
        self.assertIn("because of jobs/stop-all", go())  # without it the run goes on
        self.assertEqual(len(self.ran()), 7)

    def test_the_release_check(self):
        pins, places = made_up(self.lab)
        self.write_ab(pins)
        env = {f"HLAB_{k}": str(v) for k, v in places.items()}
        (self.lab / "cache/gateway-net.yaml").write_text("networks:\n  gw:\n    name: net\n")
        commit = subprocess.run(["git", "-C", str(self.lab / "awl"), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        self.assertIn(f"nothing is drawn for {commit}", self.one("check", "rel", *self.build, code=2, **env))
        self.assertFalse((self.lab / "scorecard/filled/rel.json").exists())
        draw = release_check.make(self.lab, commit)
        self.one("check", "rel", *self.build, **env)
        exp, tasks = self.written("rel"), release_check.tasks(draw)
        self.assertEqual((sorted(exp["tasks"]), exp["purpose"], [a["label"] for a in exp["arms"]], exp["setup"]), (sorted(tasks), "check", ["awl"], "local-llm"))
        self.assertEqual(sorted(t for _, t in self.ran()), sorted(tasks))
        pages = self.lab / "jobs/pages/rel"
        scores, report = (pages / "scores.md").read_text(), (pages / "report.md").read_text()
        lost = exp["tasks"][0]  # awl fails its first task
        for title, part in (("Terminal-Bench 4.1", tasks[:4]), ("SWE-bench Multilingual 1.0", tasks[4:])):
            self.assertIn(f"## {title}, awl: {len(part) - (lost in part)} of {len(part)} solved", scores)
        self.assertIn(f"| {lost} | no |", scores)
        self.assertTrue(report.startswith("**A release check, not a score."))
        for text in (scores, report):
            for word in ("Terminal-Bench 2.1", "DeepSWE", r"Pi\b", "%", "[Vv]erdict yet", "Overall", "public board", "interval "):
                self.assertNotRegex(text.replace("No rate, no interval and", ""), word)
        self.assertIn("goes on", self.one("check", "rel", *self.build, **env))
        self.assertEqual(len(self.ran()), 14)
        for text in (scores, report):
            self.assertIn("Attempts without a verdict: 0 of 14", text)
        self.assertRegex(scores, r"\| no \|\n")  # looked nothing up
        draw["oracle"][tasks[0]] = [dict(job="o", outcome="fails")] * 2
        with self.assertRaisesRegex(release_check.ab.Refused, "the model has run on these tasks"):
            release_check.replace(self.lab, draw, tasks[0], "why")

    def write_ab(self, pins):
        """The stand-in for ab.py that takes the made-up datasets for the pinned ones."""
        (self.lab / "ab.py").write_text((self.lab / "ab.py").read_text().replace("sys.exit(", "".join(
            f"ab.board_setup.DATASETS[{k!r}] = ab.board_setup.DATASETS[{k!r}]._replace(pin={x.pin!r})\n" for k, x in pins.items()) + "sys.exit("))

    def removed(self):
        """The containers that were taken down, and the log starts anew."""
        log = self.lab / "docker.log"
        lines = log.read_text().splitlines()
        log.unlink()
        return [x.removeprefix("rm -f ") for x in lines[max((i for i, x in enumerate(lines) if not x.startswith("rm ")), default=-1) + 1:]]

    def test_the_proxy_and_the_relay_go_however_it_ends(self):
        relay = "hlab-proxy-public-record"
        self.one("shakedown", "a", *self.build, HLAB_ENV="", HOME=str(self.lab), code=2)  # no key file, so no proxy
        self.assertEqual(self.removed(), [relay, "hlab-proxy-public"])
        (self.lab / "jobs/stop-a").touch()
        self.assertIn("stopped between two tasks", self.one("shakedown", "a", *self.build, code=1))
        self.assertLess((self.lab / "docker.log").stat().st_mtime_ns, (self.lab / "jobs/pages/a/scores.md").stat().st_mtime_ns)  # before the pages
        self.assertEqual(self.removed(), [relay])  # the proxy was given, so it is not this script's
        (self.lab / "jobs/stop-a").unlink()
        harbor = self.lab / "bin/harbor"
        harbor.write_text(harbor.read_text().replace("import json, os, pathlib, sys\n", "import json, os, pathlib, sys, time\n").replace("calls = [", "time.sleep(60)\ncalls = [", 1))
        p = subprocess.Popen([str(ROOT / "scripts/local-llm.sh"), "shakedown", "a", *self.build], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        end = time.monotonic() + 30
        while not self.ran() and time.monotonic() < end:
            time.sleep(0.05)
        os.killpg(p.pid, signal.SIGTERM)  # as systemd stops a unit
        p.wait(30)
        self.assertEqual((len(self.ran()), self.removed()), (1, [relay]))

    def test_a_refused_start_takes_nothing_from_a_run_of_another_checkout(self):
        docker = self.lab / "bin/docker"
        docker.write_text(docker.read_text().replace("echo local-engine;;", "echo local-engine; echo hlab-proxy-public-record;;"))
        (self.lab / "harbor-alive").touch()
        text = self.one("shakedown", "a", *self.build, code=2)
        self.assertIn("record-up: a Harbor job is running, and the relay may be serving it", text)
        self.assertIn("the proxy and the relay were left running", text)
        self.assertEqual(self.removed(), [])

    def test_what_is_refused(self):
        for args in ([], ["shakedown", "a"], ["causes", "a", "list"], ["sample", "a"], ["check", "a"], ["else", "a"]):
            self.assertIn("scripts/local-llm.sh shakedown NAME BINARY COMMIT", self.one(*args, code=2))
        engine = (self.lab / "bin/docker").read_text()
        (self.lab / "bin/docker").write_text(re.sub("--top-k 64", "--top-k 40", engine))
        self.assertIn('lack "--top-k 64"', self.one("shakedown", "a", *self.build, code=2))
        self.assertEqual(self.ran(), [])
