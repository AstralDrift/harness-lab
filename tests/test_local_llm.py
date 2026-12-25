"""The public local model board's setup: what each harness is started with, the second try, the stop file and the board's scores."""
import asyncio
import contextlib
import io
import json
import os
import subprocess
import tempfile
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import TestCase, mock

import ab
import board_setup
import index
import record
import records
import side
import test_versus
import versus
from test_ab import ADAPTER, Lab, on_wait

REACH, ANSWERS = getattr(ab, "reach"), getattr(ab, "answers", None)  # the real ones: the lab's setUp puts stand-ins there
TOML = '[environment]\ncpus = {}\nmemory_mb = {}\n'


class Prepared(Lab):
    def setUp(self):
        super().setUp()
        (self.lab / "bin/harbor").write_text((self.lab / "bin/harbor").read_text().replace(
            'json.dumps([job, task,', 'json.dumps([job, task, sys.argv, os.environ["PYTHONPATH"],').replace(
            'job.split("-")[2]', 'job.split("-", 2)[2]').replace("import fake_trials\n", "import fake_trials\nwas = fake_trials.call\nfake_trials.call = lambda *a: dict(was(*a), sent={})\n"))
        for t, cpus in (("x", 1), ("y", 4)):
            (self.lab / f"cache/terminal-bench-2-1/tasks/{t}/task.toml").write_text(TOML.format(cpus, 2048 * cpus))
        subprocess.run([*self.data, "commit", "-qam", "sizes"], check=True)
        pin = subprocess.run([*self.data, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        awl = {k: v for k, v in dict(self.exp["arms"][1], label="awl").items() if k != "env"}
        self.exp.update(setup="local-llm", effort="default", tasks=["x", "y"], arms=[awl, dict(label="pi", agent="pi-board")])
        for p in (mock.patch.object(ab, "DATASET", pin), mock.patch.dict(os.environ, HLAB_CTX="262144", HLAB_EFFORT="default", HLAB_PROXY_IP="10.0.0.9")):
            p.start()
            self.addCleanup(p.stop)


class Setup(Prepared):
    def test_both_get_the_setup(self):
        code, _, err = self.ab("run")
        self.assertEqual(code, 0, err)
        ran = {r[0].split("-", 2)[2]: (" ".join(r[2]), r[3], r[4]) for r in self.ran()}
        self.assertEqual(list(ran), ["500-awl", "501-pi", "502-pi", "503-awl"])
        for argv, _, _ in ran.values():
            for part in ("--timeout-multiplier 2.5", "--environment-build-timeout-multiplier 3", "-r 0", "--cpus limit"):
                self.assertIn(part, argv)
        self.assertIn("--override-cpus 2 --memory limit --override-memory-mb 8192", ran["500-awl"][0])
        self.assertIn("--override-cpus 8 --memory limit --override-memory-mb 8192", ran["503-awl"][0])
        self.assertIn("-a awl_board:Awl", ran["500-awl"][0])
        self.assertEqual({k: ran["500-awl"][2][k] for k in ("AWL_REASONING", "AWL_MAX_TOKENS")}, {"AWL_REASONING": "off", "AWL_MAX_TOKENS": "32768"})
        for part in ("pi_agent:BoardPi", "version=1.10.0", "context_window=262144", "max_tokens=32768"):
            self.assertIn(part, ran["501-pi"][0])
        self.assertNotIn("effort", ran["501-pi"][0])
        self.assertEqual(ran["501-pi"][2], {})

    def test_a_gap_is_run_once_more(self):
        (self.lab / "outcomes.json").write_text(json.dumps({"500-awl": "noverdict", "502-pi": "noverdict", "502-pi-again": "noverdict"}))
        self.ab("run")
        self.assertEqual([r[0].split("-", 2)[2] for r in self.ran()], ["500-awl", "500-awl-again", "501-pi", "502-pi", "502-pi-again", "503-awl"])
        rows = {r["job"].split("-", 2)[2]: r["status"] for r in self.state()}
        self.assertEqual(rows, {"500-awl-again": "scored", "501-pi": "scored", "502-pi-again": "infra", "503-awl": "scored"})
        self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual(len(self.ran()), 6)

    def test_a_timeout_that_was_not_graded_is_run_once_more_and_one_that_was_is_not(self):
        (self.lab / "outcomes.json").write_text(json.dumps({"500-awl": "timeout-noverdict", "501-pi": "timeout"}))
        self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual([r[0].split("-", 2)[2] for r in self.ran()], ["500-awl", "500-awl-again", "501-pi", "502-pi", "503-awl"])
        awl, pi = self.state()[:2]
        self.assertEqual((awl["status"], awl["passed"], awl["first"]["reason"]), ("scored", 1, "no verifier result (AgentTimeoutError)"))
        self.assertEqual((pi["status"], pi["passed"]), ("timeout", 0))

    def test_the_stop_file_ends_it_between_two_tasks(self):
        stop = self.lab / f"jobs/stop-{self.exp['name']}"
        stop.touch()
        self.assertIn("stopped between two tasks", self.ab("run")[2])
        self.assertFalse((self.lab / "ran.jsonl").exists())
        stop.unlink()
        self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual(len(self.ran()), 4)

    def test_the_stop_file_is_looked_at_before_a_second_try(self):
        (self.lab / "outcomes.json").write_text(json.dumps({"500-awl": "noverdict"}))
        stop, harbor = self.lab / f"jobs/stop-{self.exp['name']}", self.lab / "bin/harbor"
        harbor.write_text(harbor.read_text() + f'if job.endswith("500-awl"):\n    pathlib.Path({str(stop)!r}).touch()\n')
        self.assertIn("stopped before awl-verify-500-awl-again because of", self.ab("run")[2])
        self.assertEqual([r[0] for r in self.ran()], ["awl-verify-500-awl"])
        stop.unlink()
        self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual([r[0].split("-", 2)[2] for r in self.ran()], ["500-awl", "500-awl-again", "501-pi", "502-pi", "503-awl"])

    def test_one_harness_is_enough_here_and_nowhere_else(self):
        for arms in (self.exp["arms"][:1], self.exp["arms"][1:]):
            self.exp["arms"] = arms
            self.assertEqual(self.ab("check")[0], 0)
        self.exp["arms"] = [dict(label="pi", agent="pi")]
        self.assertIn("pi-board belongs to", self.ab("check")[2])
        self.exp.update(effort="xhigh")
        self.assertIn("at the effort default", self.ab("check")[2])

    def test_neither_harness_takes_a_setting(self):
        for i, env in ((0, {"AWL_THINK_MAX": "64"}), (1, {"WINDOW": "128000"})):
            self.exp["arms"][i]["env"] = env
            self.assertIn("takes no settings", self.ab("check")[2])
            del self.exp["arms"][i]["env"]
        self.assertEqual(self.ab("check")[0], 0)

    def test_another_window_is_refused(self):
        with mock.patch.dict(os.environ, HLAB_CTX="524288"):
            self.assertIn("not the setup's 262144", self.ab("check")[2])

    def test_no_request_may_name_effort_or_sampling(self):
        self.assertEqual(self.ab("run")[0], 0)
        log = self.lab / "jobs/proxy/awl-verify-500-awl.jsonl"
        lines = [json.loads(x) for x in log.read_text().splitlines()]
        row = next(r for r in self.state() if r["job"].endswith("500-awl"))
        for sent, status in (({"max_tokens": 32768}, "scored"), ({"temperature": 1.0}, "infra"), ({"reasoning_effort": "xhigh"}, "infra")):
            log.write_text("".join(json.dumps({**x, "sent": sent}) + "\n" for x in lines))
            self.assertEqual(ab.refresh(row, self.lab / "jobs")["status"], status)


class History(Prepared):
    def installed(self, how):
        """The commands that the adapter's install sends as root."""
        sent = []

        class Agent:
            async def install(self, environment):
                sent.append("own install")

            async def exec_as_root(self, environment, command):
                sent.append(command)

        class Board(board_setup.NoHistory, Agent):
            pass
        with mock.patch.dict(os.environ, HLAB_HISTORY=how):
            asyncio.run(Board().install(None))
        return sent

    def test_only_deepswe_loses_its_history_as_on_the_board(self):
        self.assertEqual(self.installed("keep"), ["own install"])
        self.assertEqual(self.installed("/testbed"), ["own install", board_setup.STRIP.replace("@REPO@", "/testbed")])
        (self.lab / "bin/harbor").write_text((self.lab / "bin/harbor").read_text().replace(
            'with open("ran.jsonl"', 'open("history", "a").write(os.environ["HLAB_HISTORY"] + " ")\nwith open("ran.jsonl"'))
        self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual((self.lab / "history").read_text(), "keep " * 4)  # Terminal-Bench, awl and Pi alike
        with mock.patch.object(board_setup, "SWE", self.lab / "swe"):
            (self.lab / "swe/tasks/made-up").mkdir(parents=True)
            self.assertEqual([board_setup.history(self.lab, t) for t in ("made-up", "x")], ["/app", "keep"])
        rules = " ".join(versus.board_rules(["x"], 1, ["awl"])["text"])
        self.assertIn("A Terminal-Bench task keeps its /app/.git as it ships", rules)


class SecondTry(Setup):
    """The same failures of the model server for awl and for Pi. The two end differently: awl exits 1 and Pi exits 0."""

    def spoil(self, calls, bodies=None, kind="fail", twice=False):
        """The first attempt of either harness on x gets these calls. Its second try, and y, go well. `twice`: the second try too."""
        text = (self.lab / "bin/harbor").read_text()
        (self.lab / "bin/harbor").write_text(text.replace("fake_trials.trial(pathlib.Path(\"jobs\"), job, task, kind)", f"""
first = task == "x" and ({twice} or not job.endswith("-again"))
fake_trials.trial(pathlib.Path("jobs"), job, task, {kind!r} if first else kind, calls=[dict(fake_trials.call(10 + i, s, 2000, 1000, 100)) for i, s in enumerate({calls})] if first else None)
if first:
    p = next(pathlib.Path("jobs", job).glob("*__*/result.json"))
    d = json.loads(p.read_text())
    d["exception_info"] = {{"exception_type": "NonZeroAgentExitCodeError"}} if "awl" in job.split("-")[-1] else None
    p.write_text(json.dumps(d))
    if {bodies!r}:
        os.makedirs("jobs/bodies", exist_ok=True)
        pathlib.Path("jobs/bodies", job + ".jsonl").write_text({bodies!r})
"""))
        self.assertEqual(self.ab("run")[0], 0)
        return [r[0].split("-", 2)[2] for r in self.ran()], {r["arm"]: r for r in self.state() if r["task"] == "x"}

    def test_a_run_ended_by_the_server_is_repeated_for_both(self):
        ran, rows = self.spoil([200, 500, 500])
        self.assertEqual(ran, ["500-awl", "500-awl-again", "501-pi", "501-pi-again", "502-pi", "503-awl"])
        for arm, job in (("awl", "awl-verify-500-awl"), ("pi", "awl-verify-501-pi")):
            row = rows[arm]
            self.assertEqual((row["status"], row["passed"], row["calls"], row["tokens"], row["planned"]), ("scored", 1, 2, 90, job))
            self.assertEqual({k: row["first"][k] for k in ("job", "reason", "calls", "prompt", "cached", "tokens")},
                             dict(job=job, reason="the model server failed the last request (status 500), 2 of 3 in all", calls=3, prompt=6000, cached=3000, tokens=300))
            self.assertTrue((self.lab / "jobs" / job).is_dir())
        text = self.ab("report")[1]
        # 3000 uncached and 3000 cached input at 1 and 0.2, 300 output at 10/3, in thousands
        self.assertIn("- awl: 1 attempts, 3 calls, cost 5. awl-verify-500-awl x: the model server failed", text)
        self.assertIn("- pi: 1 attempts, 3 calls, cost 5. awl-verify-501-pi x: the model server failed", text)

    def none_repeated(self, calls, want=("scored", 0), **more):
        ran, rows = self.spoil(calls, **more)
        self.assertEqual(ran, ["500-awl", "501-pi", "502-pi", "503-awl"])
        self.assertEqual({a: (r["status"], r["passed"]) for a, r in rows.items()}, {"awl": want, "pi": want})

    def test_a_second_failure_ends_it_for_both(self):
        ran, rows = self.spoil([200, 500], twice=True)
        self.assertEqual(ran, ["500-awl", "500-awl-again", "501-pi", "501-pi-again", "502-pi", "503-awl"])
        for arm in ("awl", "pi"):
            self.assertEqual((rows[arm]["status"], rows[arm]["passed"], rows[arm]["reason"]), ("infra", None, "the model server failed the last request (status 500), 1 of 2 in all"))
        text = self.ab("report")[1]
        self.assertIn("- awl-verify-500-awl-again x: the model server failed the last request (status 500), 1 of 2 in all (2 calls, cost 3)", text)
        self.assertIn("- pi: 1 attempts, 2 calls, cost 3.", text)

    def test_a_passed_task_is_repeated_like_a_failed_one(self):
        ran, _ = self.spoil([200, 500], kind="pass")
        self.assertEqual(ran[:4], ["500-awl", "500-awl-again", "501-pi", "501-pi-again"])

    def test_a_trial_whose_relay_died_is_repeated(self):
        """Each trial asks twice: before it, in check(), and after it. The relay is gone after the first trial of either harness on x."""
        self.exp["rules"] = dict(rounds=1, text=["the rule"])
        there = iter([True, True, False, True, True, False, True, True, True, True, True])
        with mock.patch.object(ab, "recording", side_effect=lambda: next(there)):
            code, _, err = self.ab("run")
        self.assertEqual(code, 0, err)
        self.assertEqual([r[0].split("-", 2)[2] for r in self.ran()], ["500-awl", "500-awl-again", "501-pi", "501-pi-again", "502-pi", "503-awl"])
        self.assertEqual([(r["status"], r.get("first", {}).get("reason")) for r in self.state()],
                         [("scored", "the relay was gone when the trial ended")] * 2 + [("scored", None)] * 2)

    def test_a_gap_of_the_harness_own_making_is_not(self):
        self.none_repeated([200, 200], ("infra", None), kind="no-trajectory")

    def test_a_failure_that_the_harness_got_over_is_not(self):
        self.none_repeated([200, 500, 503, 200])

    def test_a_request_refused_as_wrong_is_not(self):
        self.none_repeated([200, 400, 400])

    def test_not_even_when_every_request_was_wrong(self):
        self.none_repeated([400])

    def test_a_reply_broken_off_by_the_server_is_repeated(self):
        head = lambda t, error: json.dumps(dict(t0=t, path="/run/j/v1/chat/completions", status=200, first_s=0.1, end_s=1.0, cut=bool(error), error=error, reply={})) + "\n"
        self.assertEqual(ab.HEAD.match(head(1, None))[2], "200")
        ran, _ = self.spoil([200, 200], bodies=head(10.5, None) + head(11.5, "IncompleteRead"))
        self.assertEqual(ran[:4], ["500-awl", "500-awl-again", "501-pi", "501-pi-again"])


class DeadEngine(Prepared):
    """The proxy answers /v1/models by itself while the engine behind it is dead."""

    def setUp(self):
        super().setUp()
        lab = self.lab
        (lab / "engine").touch()

        class Proxy(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def answer(self, status, body):
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.answer(200, b'{"data": [{"id": "m"}]}')

            def do_POST(self):
                asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with open(lab / "asked", "a") as f:
                    f.write(json.dumps([self.path, asked]) + "\n")
                up = (lab / "engine").exists()
                self.answer(200 if up else 502, b'{"choices": [{}]}' if up else b"{}")
        s = ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
        threading.Thread(target=s.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        for p in (mock.patch.object(ab, "reach", REACH), mock.patch.object(ab, "answers", ANSWERS, create=True), mock.patch.dict(os.environ, HLAB_PROXY=f"http://127.0.0.1:{s.server_port}", no_proxy="127.0.0.1")):
            p.start()
            self.addCleanup(p.stop)
        # The engine dies in the first attempt at x, and whatever runs without it fails.
        text = (lab / "bin/harbor").read_text()
        (lab / "bin/harbor").write_text(text.replace("fake_trials.trial(pathlib.Path(\"jobs\"), job, task, kind)", """
if job == "awl-verify-500-awl":
    pathlib.Path("engine").unlink()
up = pathlib.Path("engine").exists()
fake_trials.trial(pathlib.Path("jobs"), job, task, "pass" if up else "fail", calls=[dict(fake_trials.call(11), status=200 if up else 502)])
"""))

    def test_the_second_try_waits_for_the_engine_and_is_not_wasted(self):
        stop = self.lab / f"jobs/stop-{self.exp['name']}"
        with on_wait(stop.touch):
            code, out, err = self.ab("run")
        self.assertEqual([r[0].split("-", 2)[2] for r in self.ran()], ["500-awl"])  # and no JOB-again against a dead engine
        self.assertEqual(code, 1)
        self.assertIn("stopped while it waited before awl-verify-500-awl-again", err)
        self.assertIn("waiting before awl-verify-500-awl-again: the model server does not answer (status 502). ", out)
        self.assertNotIn("127.0.0.1", out + err)
        self.assertIn("To be run again when the run goes on: awl-verify-500-awl x", self.ab("report")[1])
        stop.unlink()
        naps = []

        def nap():  # the engine is back after twenty minutes
            naps.append(10)
            if len(naps) == 120:
                (self.lab / "engine").touch()
        with on_wait(nap):
            self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual(len(naps), 120)
        self.assertEqual([r[0].split("-", 2)[2] for r in self.ran()], ["500-awl", "500-awl-again", "501-pi", "502-pi", "503-awl"])
        self.assertEqual([r["passed"] for r in self.state()], [1, 1, 1, 1])
        path, asked = json.loads((self.lab / "asked").read_text().splitlines()[0])
        self.assertEqual((path, asked["max_tokens"], set(asked)), ("/run/ab-check/v1/chat/completions", 1, {"model", "messages", "max_tokens"}))

    def test_while_the_engine_is_away_another_harbor_run_and_the_disk_are_seen(self):
        for there, free, want in ((3, 100, (0, 3, 4)), (1, 5, (1, 1, 0))):  # naps until the other run has ended, GB free after the wait, (code, naps, more tasks run)
            with self.subTest(free=free):
                self.doCleanups()
                self.setUp()
                naps = []

                def nap():  # the engine comes back at once
                    naps.append(1)
                    (self.lab / "engine").touch()
                    (self.lab / "free").write_text(str(free))
                with on_wait(nap), mock.patch.object(ab, "other_harbor", lambda: 0 < len(naps) < there):
                    code, _, err = self.ab("run")
                self.assertEqual((code, len(naps), len(self.ran()) - 1), want)
                self.assertEqual("only 5 GB free on the disk" in err, free == 5)

    def test_a_check_sends_no_completion(self):
        self.assertEqual(self.ab("check")[0], 0)
        self.assertFalse((self.lab / "asked").exists())


class FullDisk(Prepared):
    """The disk fills up while a trial runs. That is no harness's doing, so it counts against none."""

    def fills(self, when, kind="fail", back=None):
        """The trials for which `when` (Python, on job) holds end like this with 0.1 GB free. `back`: the GB free again before they end."""
        file = self.lab / "bin/harbor"
        file.write_text(file.read_text().replace('fake_trials.trial(pathlib.Path("jobs"), job, task, kind)', f"""
if {when}:
    import time
    kind = {kind!r}
    pathlib.Path("free").write_text("0.1")
    if {back!r}:
        time.sleep(1.5)
        pathlib.Path("free").write_text({str(back)!r})
fake_trials.trial(pathlib.Path("jobs"), job, task, kind)"""))

    def names(self):
        return [r[0].split("-", 2)[2] for r in self.ran()]

    def test_no_try_starts_without_room(self):
        (self.lab / "free").write_text("4")
        self.assertIn("4 GB free", self.ab("check")[2])
        code, _, err = self.ab("run")
        self.assertEqual((code, self.names()), (1, []))
        self.assertIn("4 GB free", err)
        (self.lab / "free").write_text("40")
        self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual(self.names(), ["500-awl", "501-pi", "502-pi", "503-awl"])

    def test_a_failure_on_a_full_disk_is_run_again_for_both(self):
        self.fills('job in ("awl-verify-500-awl", "awl-verify-501-pi")', back=50)
        self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual(self.names(), ["500-awl", "500-awl-again", "501-pi", "501-pi-again", "502-pi", "503-awl"])
        self.assertEqual([(r["status"], r["passed"]) for r in self.state()], [("scored", 1)] * 4)
        text = self.ab("report")[1]
        for arm, job in (("awl", "500-awl"), ("pi", "501-pi")):
            self.assertRegex(text, rf"- {arm}: 1 attempts, 2 calls, .* awl-verify-{job} x: the disk was full")

    def test_a_disk_that_stays_full_stops_the_run_and_costs_no_try(self):
        for kind, reason in (("fail", "the disk was full"), ("timeout", "the disk was full"), ("crash", "Harbor ended without")):
            with self.subTest(kind):
                self.doCleanups()
                self.setUp()
                self.fills('job == "awl-verify-500-awl"', kind) if kind != "crash" else (self.lab / "bin/harbor").write_text((self.lab / "bin/harbor").read_text().replace(
                    'if kind == "crash":', 'if job == "awl-verify-500-awl":\n    pathlib.Path("free").write_text("0.1")\n    sys.exit(1)\nif kind == "crash":'))
                code, _, err = self.ab("run")
                self.assertEqual((code, self.names()), (1, ["500-awl"]))
                self.assertIn("run again to give awl-verify-500-awl its next try", err)
                self.assertEqual((self.state()[0]["status"], self.state()[0]["passed"]), ("infra", None))
                self.assertIn(reason, self.state()[0]["reason"])
                (self.lab / "free").write_text("50")
                self.assertEqual(self.ab("run")[0], 0)
                self.assertEqual(self.names(), ["500-awl", "500-awl-again", "501-pi", "502-pi", "503-awl"])
                self.assertEqual([r["passed"] for r in self.state()], [1, 1, 1, 1])

    def test_a_task_solved_on_a_full_disk_stays_solved_and_a_failure_with_room_a_failure(self):
        self.fills('job == "awl-verify-500-awl"', "pass", back=50)
        (self.lab / "outcomes.json").write_text(json.dumps({"501-pi": "fail"}))
        self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual(self.names(), ["500-awl", "501-pi", "502-pi", "503-awl"])
        self.assertEqual([(r["status"], r["passed"]) for r in self.state()[:2]], [("scored", 1), ("scored", 0)])

    def test_there_is_room_to_write_the_outcome_down(self):
        """The rest of a full disk is not enough for the state file, and without it the failure would count when the run goes on."""
        self.fills('job == "awl-verify-500-awl"')
        save, held = ab.save, []

        def full(path, state):
            held.append((next(iter(state.values()), {}).get("closed", False), sum(f.stat().st_size for f in (self.lab / "jobs").glob(".room"))))
            save(path, state)
        with mock.patch.object(ab, "save", full):
            self.ab("run")
        self.assertEqual(held, [(False, 1_000_000), (True, 0)])


class FullDiskOfAwls(Lab):
    def test_awl_against_awl_leaves_it_out_with_its_pair(self):
        FullDisk.fills(self, 'job == "awl-verify-501-new"', back=50)
        self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual([r["status"] for r in self.state()], ["scored", "infra", *["scored"] * 4])
        self.assertIn("2 complete pairs of 3", self.ab("report")[1])
        self.assertIn("- awl-verify-501-new x: the disk was full", self.ab("report")[1])


class Stopped(Prepared):
    """The runner is killed while a trial runs."""

    def killed(self, job, leaves='pathlib.Path("jobs", job).mkdir()'):
        """As the runner's own kill leaves it: the attempt is written down and has begun, and there is no result, or what `leaves` writes."""
        (self.lab / "bin/harbor").write_text(self.harbor.replace("fake_trials.trial(", f"""
if job == {job!r}:
    {leaves}
    os._exit(9)
fake_trials.trial(""", 1))
        launch = ab.launch

        def dies(t, *args):
            code = launch(t, *args)
            if t["job"] == job:
                raise KeyboardInterrupt
            return code
        with mock.patch.object(ab, "launch", dies), self.assertRaises(KeyboardInterrupt):
            self.ab("run")

    def setUp(self):
        super().setUp()
        self.harbor = (self.lab / "bin/harbor").read_text()

    def test_a_kill_uses_up_no_try_and_hides_no_attempt(self):
        (self.lab / "outcomes.json").write_text(json.dumps({"500-awl": "noverdict", "500-awl-again-2": "pass"}))
        self.killed("awl-verify-500-awl-again")
        self.assertIn("No result yet: awl-verify-500-awl-again x", self.ab("report")[1])
        self.assertIn("- awl: 1 attempts, 2 calls", self.ab("report")[1])
        self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual([r[0].split("-", 2)[2] for r in self.ran()], ["500-awl", "500-awl-again", "500-awl-again-2", "501-pi", "502-pi", "503-awl"])
        row = self.state()[0]
        self.assertEqual((row["job"], row["planned"], row["status"], row["passed"]), ("awl-verify-500-awl-again-2", "awl-verify-500-awl", "scored", 1))
        self.assertEqual([x["job"] for x in ab.attempts(row)], ["awl-verify-500-awl", "awl-verify-500-awl-again"])
        text = self.ab("report")[1]
        self.assertIn("- awl: 2 attempts", text)
        self.assertIn(f"awl-verify-500-awl-again x: {ab.STOPPED}", text)
        with contextlib.redirect_stdout(io.StringIO()):
            records.main(["check", str(self.lab / "exp.json"), "--lab", str(self.lab)])
        noted = " ".join(json.loads((self.lab / f"jobs/pages/{self.exp['name']}/records.json").read_text())["sha256"])
        self.assertIn("jobs/awl-verify-500-awl/", noted)

    def test_the_server_still_gets_only_two_tries(self):
        (self.lab / "outcomes.json").write_text(json.dumps({"500-awl": "noverdict", "500-awl-again-2": "noverdict", "500-awl-again-3": "pass"}))
        self.killed("awl-verify-500-awl-again")
        self.assertEqual(self.ab("run")[0], 0)
        self.assertNotIn("awl-verify-500-awl-again-3", [r[0] for r in self.ran()])
        self.assertEqual((self.state()[0]["status"], self.state()[0]["passed"]), ("infra", None))

    def test_a_killed_first_attempt_leaves_both_tries(self):
        (self.lab / "outcomes.json").write_text(json.dumps({"501-pi-again": "noverdict"}))
        self.killed("awl-verify-501-pi")
        self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual([r[0].split("-", 2)[2] for r in self.ran()], ["500-awl", "501-pi", "501-pi-again", "501-pi-again-2", "502-pi", "503-awl"])
        self.assertEqual(self.state()[1]["status"], "scored")

    def test_a_kill_during_the_grading_or_while_the_result_is_written_uses_up_no_try(self):
        whole = 'fake_trials.trial(pathlib.Path("jobs"), job, task, "timeout-noverdict")'
        for leaves in (whole, whole + '; next(pathlib.Path("jobs", job).glob("*__*/result.json")).write_text("{")'):
            with self.subTest(leaves):
                self.doCleanups()
                self.setUp()
                (self.lab / "outcomes.json").write_text(json.dumps({"500-awl-again": "noverdict"}))
                self.killed("awl-verify-500-awl", leaves)
                self.assertEqual(self.ab("run")[0], 0)
                self.assertEqual([r[0].split("-", 2)[2] for r in self.ran()], ["500-awl", "500-awl-again", "500-awl-again-2", "501-pi", "502-pi", "503-awl"])
                row = self.state()[0]
                self.assertEqual((row["status"], row["passed"], row["first"]["reason"]), ("scored", 1, ab.STOPPED))

    def test_a_second_try_from_before_this_rule_stays_as_it_was_recorded(self):
        (self.lab / "outcomes.json").write_text(json.dumps({"500-awl": "noverdict", "500-awl-again": "noverdict"}))
        self.assertEqual(self.ab("run")[0], 0)
        ran, row = len(self.ran()), self.state()[0]
        self.assertEqual((set(row) & {"more", "stopped"}, ab.again(row, row)), (set(), False))
        self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual(len(self.ran()), ran)


class Unfinished(Prepared):
    """A run that is still going gives no rate, only solved of finished of planned."""

    def setUp(self):
        super().setUp()
        self.exp["rules"] = dict(rounds=1, text=["the rule"])
        p = mock.patch.object(ab, "recording", return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def test_one_of_two_tasks_is_no_score(self):
        self.assertEqual(self.ab("run")[0], 0)
        file = self.lab / "scorecard/filled/ab-t.json"
        whole = file.read_text()
        file.write_text(json.dumps(json.loads(whole)[:2]))
        text = self.ab("report")[1]
        self.assertNotIn("100.0", text)
        self.assertNotRegex(text, r"[+-]\d+\.\d points")
        for arm in ("awl", "pi"):
            self.assertIn(f"- {arm}: solved 1 of 1 finished of 2 planned", text)
        self.assertIn("**No verdict yet.**", text)
        file.write_text(whole)
        self.assertIn("| awl | 2 | 2 | 0 | 2 | 100.0 |", self.ab("report")[1])

    def test_a_task_that_waits_for_its_second_try_is_not_a_zero(self):
        tasks = {t: 1 for t in ("a", "b")}
        good = dict(task="a", status="scored", passed=1, setup="local-llm", job="j")
        spoiled = dict(good, task="b", status="infra", passed=None, spoiled=True)
        text = index.score_text([good, spoiled], {"tb": list(tasks)})
        self.assertIn("solved 1 of 1 finished of 2 planned attempts", text)
        self.assertNotIn("|", text)

    def test_one_round_of_two_is_no_score(self):
        rows = [dict(task=t, status="scored", passed=1, job=t) for t in ("a", "b")]
        text = index.score_text(rows, {"tb": ["a", "b"]}, planned={"a": 2, "b": 2})
        self.assertIn("solved 2 of 2 finished of 4 planned attempts", text)
        self.assertNotIn("|", text)


class Pages(Prepared):
    def test_a_page_that_cannot_be_made_does_not_cost_the_rest(self):
        self.exp["purpose"] = "shakedown"
        (self.lab / "outcomes.json").write_text(json.dumps({"500-awl": "fail"}))
        self.assertEqual(self.ab("run")[0], 0)
        (self.lab / "jobs/bodies").mkdir()
        (self.lab / "jobs/bodies/awl-verify-500-awl.jsonl").touch()  # the proxy counted two calls
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = index.main([str(self.lab / "exp.json"), "--lab", str(self.lab)])
        self.assertEqual(code, 1)
        self.assertIn("No page for x (jobs/pages/t/x-awl-verify-500-awl.md): awl-verify-500-awl: requests and proxy log differ", out.getvalue())
        self.assertIn("Solved: y. Not solved: x. No verdict: none.", out.getvalue())


class Watched(Setup):
    def test_the_load_is_kept_and_a_busy_machine_named(self):
        quiet = dict(start=3.0, end=4.0, mean=5.0, peak=30.0, least_free_gb=6.0)
        for change, want in ((dict(), False), (dict(start=16.5), True), (dict(end=17), True), (dict(mean=20), True), (dict(least_free_gb=1.9), True)):
            self.assertEqual(ab.busy({**quiet, **change}), want, change)
        self.ab("run")
        self.assertEqual(set(self.state()[0]["load"]), set(quiet))
        file = self.lab / "scorecard/filled" / f"ab-{self.exp['name']}.json"
        rows = json.loads(file.read_text())
        for r, load in zip(rows, (dict(quiet, mean=20.0), quiet, None, quiet)):
            r["load"] = load
        file.write_text(json.dumps(rows))
        text = self.ab("report")[1]
        self.assertIn("- busy: awl x awl-verify-500-awl, load 3.0 at the start, 4.0 at the end, 20.0 on average", text)
        self.assertEqual(text.count("- busy: "), 1)
        self.assertIn("- load not recorded: awl-verify-502-pi", text)


class SameFile(Setup):
    def test_the_report_refuses_another_file(self):
        self.exp["rules"] = dict(rounds=1, text=["the rule"])
        with mock.patch.object(ab, "recording", return_value=True):
            self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual(self.ab("report")[0], 0)
        without = {k: v for k, v in self.exp.items() if k != "rules"}
        for name, main in (("records", lambda f: records.main(["check", *f])), ("index", index.main), ("side", side.main)):  # whatever reads the trials
            (self.lab / "exp.json").write_text(json.dumps(dict(self.exp, earlier={"x": 3})))
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(main([str(self.lab / "exp.json"), "--lab", str(self.lab)]), 1, name)
            self.assertIn("is not the file that 4 trials ran under", err.getvalue(), name)
        (self.lab / "exp.json").write_text(json.dumps(without))
        self.assertIn("is not the file", self.ab("report", str(self.lab / "exp.json"))[2])
        for change in (dict(rules=dict(rounds=1, text=["another"])), dict(tasks=["y", "x"]), dict(earlier={"x": 3}), dict(purpose="shakedown")):
            was = dict(self.exp)
            self.exp.update(change)
            code, _, err = self.ab("report")
            self.assertEqual(code, 1, change)
            self.assertIn("is not the file that 4 trials ran under (awl-verify-500-awl first)", err)
            self.exp = was

    def test_a_shakedown_claims_nothing(self):
        self.exp.update(rules=dict(rounds=1, text=["the rule"]), purpose="shakedown", earlier={"x": 60})
        with mock.patch.object(ab, "recording", return_value=True):
            self.ab("run")
        text = self.ab("report")[1]
        self.assertTrue(text.startswith("**A shakedown, not a score."), text[:80])
        self.assertIn("60 on 1 of 2 tasks. x 60. No saved trial on the other 1.", text)
        self.assertIn("## Solves and cost, 2 tasks", text)
        for word in ("by the rules fixed", "Score", "Overall", "never been run on"):
            self.assertNotIn(word, text)

    def test_a_full_run_shows_the_tasks_awl_never_saw_apart(self):
        self.exp.update(rules=dict(rounds=1, text=["the rule"]), earlier={"x": 60})
        with mock.patch.object(ab, "recording", return_value=True):
            self.outcomes(**{"_502-pi": "fail"})
            self.ab("run")
        text = self.ab("report")[1].partition("Only the 1 tasks awl had never been run on:\n\n")[2].partition("\n\n## ")[0]
        self.assertIn("| pi | 1 | 1 | 0 | 0 | 0.0 |", text)
        self.assertIn("| awl | 1 | 1 | 0 | 1 | 100.0 |", text)
        self.exp["earlier"]["y"] = 1
        self.assertIn("awl had been run on every one of these tasks before", ab.unseen_text([], self.exp, (1, 1, 1)))


class Leftovers(TestCase):
    def test_only_the_containers_of_this_labs_trials_go(self):
        said = ("aaa t__1__env /lab/jobs/awl-verify-500-awl/t__1/agent \nbbb t__1__env \nccc other__2__env /lab/jobs/awl-verify-50-awl/o__2/agent \nddd  /home \n"
                "eee  /lab/jobs/proxy \nfff far__3__env /lab2/jobs/awl-verify-1-awl/f__3/agent \nggg near__4__env /lab/jobs/wide10-glimmer-awl/n__4/agent \n")
        sent = []

        def run(cmd, **_):
            sent.append(cmd)
            return types.SimpleNamespace(stdout="aaa bbb ccc ddd eee fff ggg" if cmd[1] == "ps" else said)
        with mock.patch.object(ab.subprocess, "run", run), contextlib.redirect_stdout(io.StringIO()) as out:
            ab.clear_leftovers(Path("/lab/jobs"))
        self.assertEqual([c[-1] for c in sent if c[1] == "rm"], ["aaa", "bbb", "ccc"])
        self.assertEqual(out.getvalue().splitlines()[1:], ["left by a trial that was killed, removed: container bbb of awl-verify-500-awl",
                                                           "left by a trial that was killed, removed: container ccc of awl-verify-50-awl"])


class Order(TestCase):
    def test_the_known_tasks_are_dealt_evenly(self):
        known = sorted(board_setup.read(board_setup.LISTS["wide20"]))
        names = known + [f"n{i:02}" for i in range(68)]
        got = board_setup.ordered(names)
        self.assertEqual(sorted(got), sorted(names))
        self.assertEqual([sum(t in known for t in got[i:i + 22]) for i in (0, 22, 44, 66)], [5, 5, 5, 5])
        self.assertEqual(got, board_setup.ordered(names[::-1]))


class Rules(TestCase):
    def test_what_is_written_down(self):
        text = lambda n, who, picked: " ".join(versus.board_rules([f"t{i}" for i in range(n)], 1, who, picked, {"t0": 60}, [versus.PI_SETTINGS])["text"])
        self.assertIn("awl was run 60 times before on 1 of these 88 tasks", text(88, ["awl", "pi"], None))
        self.assertIn("reserveTokens 16384", text(88, ["awl", "pi"], None))
        self.assertIn("a 1-minute load above 16", text(88, ["awl"], None))
        self.assertIn("not a score", text(6, ["pi"], "causes"))
        self.assertNotIn("wins on solves", text(6, ["awl", "pi"], "causes"))
        self.assertIn("wins on solves", text(88, ["awl", "pi"], None))
        self.assertIn("run once more", text(88, ["awl", "pi"], None))
        for who in (["awl", "pi"], ["awl"], ["pi"]):
            self.assertIn("A task not solved while less than 2 GB were free there is spoiled too, for every harness", text(88, who, None))
        self.assertNotIn("not run again", text(88, ["awl", "pi"], None))
        self.assertNotIn("60 pairs", text(88, ["awl", "pi"], None))
        self.assertIn("Settings: each harness is told the same window", text(88, ["awl"], None))
        self.assertIn("also a service it left running for the grader. The board's runner stops only the process group of its agent's command. "
                      "So on Terminal-Bench this can cost awl a task on which its time ran out. Pi is not stopped: Harbor leaves it running", text(88, ["awl", "pi"], None))
        self.assertIn("The board's Pi could not, and it reached the web only over HTTP and HTTPS through a filter. How many tasks that touches is not known.", text(88, ["awl"], None))
        self.assertIn("It leaves such a task out, unless the time had run out: that is a miss there at once, and here when the second attempt's time runs out without a verdict too. The board also grades an attempt that ends on a reply the server cannot parse", text(88, ["awl"], None))
        self.assertNotIn("Pi is not stopped", text(88, ["awl"], None))
        self.assertNotIn("DeepSWE: v1.0", text(88, ["awl"], None))

    def test_what_is_written_down_for_deepswe(self):
        tasks = ["made-up", "testem-per-launcher-reports", "updo-policy-alerting"]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(board_setup, "SWE", Path(tmp)):
            for t in tasks:
                (Path(tmp) / "tasks" / t).mkdir(parents=True)
            score, sample = (" ".join(versus.board_rules([*tasks, "x"], 1, ["awl"], purpose)["text"]) for purpose in (None, "shakedown"))
            alone = " ".join(versus.board_rules(tasks, 1, ["awl"])["text"])
        self.assertIn("DeepSWE: v1.0, commit c33fa70 of https://github.com/datacurve-ai/deep-swe, with the board's changes to it (9dab38d, made by scripts/board_setup.py): "
                      "the agent is offline but for the model, the grader is online", score)
        self.assertIn("without that: narwhals-rolling-window-suite, skrub-duration-encoding, langchain-request-coalescing. "
                      "The grader looks at the files as the agent leaves them, so nothing has to be committed.", score)
        self.assertIn("2 of these 3 tasks may be touched by that (tasks/deepswe-localhost.txt), and scores.md gives the score without them too.", score)
        self.assertIn("2 of these 3 tasks may be touched by that (tasks/deepswe-localhost.txt). ", sample)
        self.assertIn("the later commits themselves where git gc works", score)
        self.assertEqual((score.count("Localhost on Terminal-Bench"), alone.count("Localhost on Terminal-Bench")), (1, 0))

    def test_awl_settings_are_all_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            git = ["git", "-c", "user.name=t", "-c", "user.email=t@localhost", "-c", "commit.gpgsign=false", "-C", tmp]
            said = "| Setting | Default | What |\n|---|---|---|\n| `AWL_RETRIES` | `5` | r |\n| `AWL_MAX_TOKENS` | 0 | m |\n| `AWL_NEW` |  | n |\n\nAlso `AWL_ODD`.\n"
            (Path(tmp) / "docs").mkdir()
            (Path(tmp) / "docs/settings.md").write_text(said)
            for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "one"]):
                subprocess.run([*git, *args], check=True)
            self.assertEqual(versus.awl_settings(tmp, "HEAD"),
                             "awl: AWL_REASONING=off (no effort sent), AWL_MAX_TOKENS=32768, AWL_SANDBOX=off (the task's container is the sandbox); window 262144 from /v1/models. "
                             "Shipped defaults, from its docs/settings.md: AWL_RETRIES 5, AWL_NEW (empty). Named there without a default in a table, and not set: AWL_ODD.")
            (Path(tmp) / "docs/settings.md").write_text("nothing\n")
            subprocess.run([*git, "commit", "-qam", "two"], check=True)
            with self.assertRaisesRegex(ab.Refused, "could not list awl's settings"):
                versus.awl_settings(tmp, "HEAD")


class Relayed(TestCase):
    def test_what_the_relay_writes_is_what_the_rule_reads(self):
        """The runner reads the relay's lines with a pattern, so the two must not drift apart."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(record.LAST, clear=True):
            (Path(tmp) / "bodies").mkdir()
            for status, first, cut, error in ((200, 0.5, False, None), (502, None, False, "ConnectionRefusedError"), (200, 0.1, True, "IncompleteRead"), (200, None, True, "BrokenPipeError")):
                record.keep(Path(tmp) / "bodies", "j", dict(t0=12.5, path="/run/j/v1/chat/completions", status=status, first_s=first, end_s=1.0, cut=cut, error=error, reply={}), b'{"messages": []}')
            self.assertEqual(ab.relayed(Path(tmp), "j"), [(12.5, 200, False), (12.5, 502, False), (12.5, 200, True), (12.5, 200, False)])
            for error, by in (("ConnectionResetError", "server"), ("ConnectionResetError", "client"), ("NoEnd", "server")):
                record.keep(Path(tmp) / "bodies", "k", dict(t0=12.5, path="/run/k/v1/chat/completions", status=200, first_s=0.1, end_s=1.0, cut=True, error=error, by=by, reply={}), b'{"messages": []}')
            self.assertEqual([x[2] for x in ab.relayed(Path(tmp), "k")], [True, False, True])


class Scores(TestCase):
    def test_the_published_row(self):
        near = lambda got, want: [self.assertAlmostEqual(a, b, delta=0.06) for a, b in zip(got, want)]
        tb, swe = index.published("tb"), index.published("swe")
        near(index.index(tb, swe), (71.4, 66.1, 76.8))  # as the board has it
        near(index.interval("swe", [1] * 75 + [0] * 37), (67.0, 57.8, 75.0))  # its first attempt, by itself
        self.assertEqual([round(index.chance(k, n), 1) for k in ("tb", "swe") for n in (1, 3)], [8.7, 6.5, 8.9, 6.3])

    def text(self, solved, n=88):
        known = board_setup.read(board_setup.LISTS["wide20"])
        tasks = known + [f"n{i}" for i in range(68)]
        rows = [dict(task=t, status="scored", passed=int(i < solved)) for i, t in enumerate(tasks[:n])]
        return index.score_text(rows, {"tb": tasks})

    def test_the_words_follow_from_the_numbers(self):
        text = self.text(68)
        self.assertIn("| Terminal-Bench 2.1, 88 tasks | 77.3 |", text)
        self.assertIn("of these, the 68 awl was not developed with | 70.6 |", text)
        self.assertIn("awl here minus Pi published +2.3 points, both counted the board's way. The intervals overlap. "
                      "Pi's figure is the mean of 2 attempts at each task (74.7, 75.0), ours of 1. "
                      "Two equally good harnesses lie up to 9 points apart by luck alone on these tasks, so this is too close to call.", text)
        self.assertIn("The rest is the luck of Pi's 2 attempts, which stays.", text)
        self.assertIn("- Terminal-Bench 2.1: awl could use localhost inside the container and the board's Pi could not, and that Pi reached the web only over HTTP and HTTPS through a filter. "
                      "How many tasks that touches is not known.", text)
        self.assertIn("more than luck explains", self.text(80))
        self.assertIn("No score before all have run", self.text(20, 20))

    def test_the_tasks_awl_never_saw_have_a_line_of_their_own(self):
        rows = [dict(task=f"n{i}", status="scored", passed=int(i >= 44)) for i in range(88)]
        tasks = [f"n{i}" for i in range(88)]
        said = lambda known: index.score_text(rows, {"tb": tasks}, known=known)
        self.assertIn("of these, the 44 awl had never been run on | 100.0 |", said({t: int(i < 44) for i, t in enumerate(tasks)}))
        self.assertIn("only 5 tasks awl had never been run on, 5 solved", said({t: int(i < 83) for i, t in enumerate(tasks)}))
        self.assertIn("there is no task awl had never been run on", said(dict.fromkeys(tasks, 2)))

    def test_a_task_without_a_verdict_is_not_solved(self):
        rows = [dict(task=f"n{i}", status="infra" if i < 4 else "scored", passed=None if i < 4 else 1) for i in range(88)]
        text = index.score_text(rows, {"tb": [f"n{i}" for i in range(88)]})
        self.assertIn("| Terminal-Bench 2.1, 88 tasks | 95.5 | 91.0 to 99.9 | 100.0 | 100.0 to 100.0 | 75.0 | 66.8 to 83.2 |", text)
        self.assertIn("+25.0 points, both counted the board's way, and +20.5 by the strict score", text)
        self.assertIn("84 of 88 tasks have a verdict. The first score counts the others as not solved. "
                      "The second leaves them out as the board does, but for a time limit, which is a miss there too. "
                      "The board also grades an attempt that ends on a reply its server cannot parse, and here that is left out, so the second score may be a little too high. "
                      "The board shows no score under 85.", text)
        rows[0]["reason"] = "no verifier result (AgentTimeoutError)"  # a miss on the board too
        self.assertIn("| 95.5 | 91.0 to 99.9 | 98.8 | 96.5 to 100.0 |", index.score_text(rows, {"tb": [f"n{i}" for i in range(88)]}))

    def test_deepswe_has_a_wilson_interval_for_one_attempt_and_a_t_interval_for_more(self):
        tasks = [f"n{i}" for i in range(113)]
        rows = [dict(task=t, status="scored", passed=int(i < 75)) for i, t in enumerate(tasks)]
        self.assertIn("| DeepSWE v1.0, 113 tasks | 66.4 | 57.3 to 74.4 | 66.4 | 57.3 to 74.4 | 67.8 | 61.0 to 74.7 |", index.score_text(rows, {"swe": tasks}))
        self.assertIn("| DeepSWE v1.0, 113 tasks | 66.4 | 57.5 to 75.2 |", index.score_text(rows * 2, {"swe": tasks}, planned=dict.fromkeys(tasks, 2)))

    def test_deepswe_is_also_scored_without_the_tasks_that_localhost_touches(self):
        self.assertEqual((len(index.LOCALHOST), len(set(index.LOCALHOST))), (19, 19))
        tasks = index.LOCALHOST + [f"n{i}" for i in range(94)]
        text = index.score_text([dict(task=t, status="scored", passed=int(t in index.LOCALHOST or t < "n5")) for t in tasks], {"swe": tasks})
        self.assertIn("| DeepSWE v1.0, 113 tasks | 56.6 |", text)
        self.assertIn("| of these, the 94 not on the localhost list | 47.9 |", text)
        self.assertIn("19 tasks may be touched by that (tasks/deepswe-localhost.txt), so the score is given without them too.", text)

    def test_a_cause_that_was_filled_in_stays(self):
        row = dict(task="t", job="j", status="infra", passed=None, reason="r", calls=3, tokens=5, agent_s=60, failed_tests=["a"])
        first = index.failures_text([row], Path("/"))
        self.assertIn("| t | j | no verdict: r | 3 | 0 | 5 | 1.0 | 1 | ? |", first)
        again = index.failures_text([row], Path("/"), first.replace("| ? |", "| looped on a build |"))
        self.assertIn("| 1 | looped on a build |", again)
        self.assertIn("| 1.0 | ? | ? |", index.failures_text([dict(row, failed_tests=[])], Path("/")))  # no list of tests is not zero tests


class Nudges(TestCase):
    def test_an_empty_end_is_nudged_up_to_three_times(self):
        base = test_versus.PiAdapter.adapter(self, "pi --print --session-dir /s {} 2>&1 </dev/null | tee /logs/pi.txt")
        Board = base.run.__globals__["BoardPi"]
        end = lambda **m: json.dumps({"type": "message_end", "message": {"role": "assistant", **m}})
        empty, said = end(content=[{"type": "thinking", "thinking": "x"}]), end(content=[{"type": "text", "text": "done"}])
        for outs, nudges in (([said], 0), ([empty, said], 1), ([empty] * 9, 3), ([end(content=[], stopReason="error")], 0)):
            left = iter(outs)

            class Box:
                async def upload_file(self, source, target):
                    pass

                async def exec(self, command):
                    return types.SimpleNamespace(stdout="noise\n" + next(left))
            pi = Board()
            pi.environment_logs_dir, pi._OUTPUT_FILENAME = Path("/logs"), "pi.txt"
            asyncio.run(pi.run("do it", Box(), None))
            again = [c for c in pi.sent if "--continue" in c]
            self.assertEqual(len(again), nudges)
            for c in again:
                self.assertTrue(c.startswith("pi --print --session-dir /s --continue 'Your last reply was empty."), c)
                self.assertTrue(c.endswith("2>&1 </dev/null | tee -a /logs/pi.txt"), c)


class Write(Lab):
    def call(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            try:
                return versus.main([*args, "--lab", str(self.lab)]), out.getvalue() + err.getvalue()
            except SystemExit as e:
                return e.code, err.getvalue()

    def test_pi_alone_on_a_list_is_for_causes(self):
        (self.lab / "failed.txt").write_text("y\nx\n")
        code, text = self.call("why", "--first-job", "700", "--setup", "local-llm", "--harness", "pi", "--tasks", str(self.lab / "failed.txt"))
        self.assertEqual(code, 0, text)
        exp = json.loads((self.lab / "scorecard/filled/why.json").read_text())
        self.assertEqual((exp["purpose"], exp["effort"], exp["arms"]), ("causes", "default", [dict(label="pi", agent="pi-board", env={})]))
        self.assertIn("jobs 700 to 701", text)

    def test_an_old_adapter_is_refused_before_anything_is_written(self):
        file = self.lab / "awl/arena/harbor/awl_agent.py"
        file.write_text(ADAPTER.replace("'p=$(cat /instruction) && awl -p \"$p\"'", 'f"awl -p {instruction}"'))
        (self.lab / "failed.txt").write_text("y\nx\n")
        code, text = self.call("why", "--setup", "local-llm", "--harness", "pi", "--tasks", str(self.lab / "failed.txt"))
        self.assertEqual((code, text), (1, "versus: the awl adapter puts the task text on the shell's command line; take one that passes it in a file (awl's main does). "
                                           "Set AWL_REPO to a newer awl checkout\n"))
        self.assertEqual((list(self.lab.glob("scorecard/filled/*")), (self.lab / "jobs/claims").exists()), ([], False))

    def test_refusals(self):
        for args, why in ((["a", "--setup", "local-llm", "--set", "tb"], "awl needs the first two"), (["a", "--setup", "local-llm", "--harness", "pi"], "--set or --tasks"),
                          (["a", "b", "c", "--set", "tb"], "go with --setup"),
                          (["a", "b", "c", "--setup", "local-llm", "--set", "tb", "--env", "AWL_CTX=1"], "takes no --env")):
            code, text = self.call(*args, "--first-job", "1")
            self.assertEqual(code, 2)
            self.assertIn(why, text)
