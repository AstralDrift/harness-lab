import contextlib
import fcntl
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ab
from fake_trials import call, trial

ADAPTER = '''
env = {k: v for k, v in os.environ.items() if k.startswith("AWL_") and k not in ("AWL_BIN", "AWL_KEY", "AWL_TB_DEADLINE")}

class Awl:
    async def run(self, instruction, environment, context):
        file.write_bytes(instruction.encode())
        await environment.upload_file(file, "/instruction")
        await self.exec_as_agent(environment, command='p=$(cat /instruction) && awl -p "$p"')
'''
# Stands in for Docker, which holds no container. The machine's own is never asked: it may be busy, stuck or not there.
DOCKER = '#!/bin/sh\necho "$@" >>"${0%/*}/../docker.log"\n'
# Stands in for Harbor. The trial's outcome comes from outcomes.json, keyed by job number.
HARBOR = '''#!/usr/bin/env python3
import json, os, pathlib, sys
if "--version" in sys.argv:
    sys.exit(print("0.24.0"))
arg = dict(zip(sys.argv, sys.argv[1:]))
job, task = arg["--job-name"], arg["-i"]
with open("ran.jsonl", "a") as f:
    f.write(json.dumps([job, task, {k: v for k, v in os.environ.items() if k.startswith("AWL_")}]) + "\\n")
sys.path.insert(0, os.environ["TESTS"])
import fake_trials
kind = json.load(open("outcomes.json")).get(job.split("-")[2], "pass")
if kind == "crash":
    sys.exit(1)
if kind == "retried":  # as Harbor does it: the failed attempt's folder goes, and the next one takes its name
    import shutil, time
    d = pathlib.Path("jobs", job, task + "__x10")
    for n in (1, 2):
        (d / "agent/state").mkdir(parents=True)
        (d / "config.json").write_text("{}")
        (d / "agent/awl.log").write_text(f"attempt {n}")
        os.symlink("/etc/passwd", d / "agent/link")
        time.sleep(0.4)
        with open(d / "agent/awl.log", "a") as f:
            f.write(", last words")
        shutil.rmtree(d)
    pathlib.Path("jobs", job, "result.json").write_text(json.dumps({"stats": {"n_retries": 2}}))
fake_trials.trial(pathlib.Path("jobs"), job, task, kind)
'''


def on_wait(act):
    """act() in place of every sleep of ab.wait(). subprocess sleeps too, for much shorter, while it waits for a program with a time limit."""
    real = time.sleep
    return mock.patch.object(ab.time, "sleep", lambda s: act() if s == 10 else real(s))


class Lab(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lab = Path(tmp.name)
        for d in ("jobs/proxy", "bin", "awl/arena/harbor", *(f"cache/terminal-bench-2-1/tasks/{t}" for t in "xy")):
            (self.lab / d).mkdir(parents=True)
        for t in "xy":
            (self.lab / f"cache/terminal-bench-2-1/tasks/{t}/task.toml").touch()
        self.data = ["git", "-c", "user.name=t", "-c", "user.email=t@localhost", "-C", str(self.lab / "cache/terminal-bench-2-1")]
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "tasks"]):
            subprocess.run([*self.data, *args], check=True)
        pin = subprocess.run([*self.data, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        (self.lab / "cache/gateway-net.yaml").touch()
        (self.lab / "awl/arena/harbor/awl_agent.py").write_text(ADAPTER)
        (self.lab / "bin/harbor").write_text(HARBOR)
        (self.lab / "bin/docker").write_text(DOCKER)
        for name in ("harbor", "docker"):
            (self.lab / "bin" / name).chmod(0o755)
        self.outcomes()
        for name in ("old", "new"):
            (self.lab / name).write_bytes(name.encode() + b"\0AWL_THINK_MAX\0AWL_PROFILE\0AWL_SYSTEM\0AWL_REASONING\0")
            self.patch(name).write_text("commit " + "a" * 40 + "\n")
        self.exp = dict(name="t", model="m", effort="xhigh", first_job=500, tasks=["x", "y", "x"], arms=[
            dict(label=n, binary=n, sha256=hashlib.sha256((self.lab / n).read_bytes()).hexdigest()) for n in ("old", "new")])
        self.exp["arms"][1]["env"] = {"AWL_THINK_MAX": "64"}
        env = dict(HLAB_PROXY="http://secret-address", HLAB_MODEL="m", HLAB_EFFORT="xhigh", AWL_REPO=str(self.lab / "awl"),
                   AWL_THINK_MAX="host", TESTS=str(Path(__file__).parent), PATH=f"{self.lab}/bin:{os.environ['PATH']}")
        for p in (mock.patch.dict(os.environ, env), mock.patch.object(ab, "reach", return_value=None), mock.patch.object(ab, "answers", return_value=None), mock.patch.object(ab, "DATASET", pin),
                  mock.patch.object(ab, "other_harbor", return_value=False), mock.patch.object(ab.shutil, "disk_usage", self.disk)):
            p.start()
            self.addCleanup(p.stop)

    def disk(self, path):
        """The machine's own disk is never looked at. A test may write how many GB are free."""
        file = self.lab / "free"
        return types.SimpleNamespace(free=1e9 * float(file.read_text() if file.exists() else 100))

    def patch(self, name):
        return self.lab / (hashlib.sha256((self.lab / name).read_bytes()).hexdigest() + ".patch")

    def outcomes(self, **kinds):
        (self.lab / "outcomes.json").write_text(json.dumps({k[1:]: v for k, v in kinds.items()}))

    def ab(self, command, *args):
        """(exit code, stdout, stderr)"""
        if not args:
            (self.lab / "exp.json").write_text(json.dumps(self.exp))
            args = [str(self.lab / "exp.json")]
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            code = ab.main([command, "--lab", str(self.lab), *args])
        return code, out.getvalue(), err.getvalue()

    def ran(self):
        path = self.lab / "ran.jsonl"
        return [json.loads(s) for s in path.read_text().splitlines()] if path.exists() else []

    def state(self):
        return json.loads((self.lab / "scorecard/filled/ab-t.json").read_text())


class Check(Lab):
    def test_ok_starts_nothing(self):
        code, out, _ = self.ab("check")
        self.assertEqual((code, out), (0, "ok: 6 trials, awl-verify-500-old to awl-verify-505-old, 0 already started\n"))
        self.assertEqual(self.ran(), [])

    def test_problems(self):
        (self.lab / "new").write_bytes(b"other")
        (self.lab / "jobs/proxy/awl-verify-503-control.jsonl").touch()
        self.exp["tasks"].append("z")
        del os.environ["HLAB_MODEL"]
        code, _, err = self.ab("check")
        self.assertEqual(code, 1)
        for text in ("new: sha256 is", "AWL_THINK_MAX unsupported: this binary does not know it", "no task z",
                     "job number taken: awl-verify-503-control.jsonl", "HLAB_MODEL is not set"):
            self.assertIn(text, err)
        self.assertNotIn("secret-address", err)

    def test_harbor_and_the_dataset_are_the_pinned_ones(self):
        task = self.lab / "cache/terminal-bench-2-1/tasks/x/task.toml"
        task.write_text("changed")
        self.assertIn("terminal-bench-2-1 has local changes", self.ab("check")[2])
        subprocess.run([*self.data, "commit", "-qam", "changed"], check=True)
        self.assertIn("terminal-bench-2-1 is not a checkout of", self.ab("check")[2])
        (self.lab / "bin/harbor").write_text(HARBOR.replace("0.24.0", "0.25.0"))
        self.assertIn("harbor is 0.25.0, not 0.24.0", self.ab("run")[2])
        self.assertEqual(self.ran(), [])

    def test_a_binary_needs_its_source_beside_it(self):
        self.ab("run")
        self.assertEqual(self.state()[1]["patch_sha256"], hashlib.sha256(self.patch("new").read_bytes()).hexdigest())
        self.patch("new").write_text("commit abc\n")
        self.assertIn("awl-verify-501-new was run with a different patch_sha256", self.ab("run")[2])
        self.exp.update(name="u", first_job=600)
        self.assertIn("new: the first line of", self.ab("check")[2])
        self.patch("new").unlink()
        self.assertIn(f"new: no source: {self.patch('new').name} must lie beside the binary", self.ab("run")[2])
        self.assertEqual(len(self.ran()), 6)

    def test_an_experiment_from_before_goes_on_and_reports(self):
        self.ab("run")
        rows = [{k: v for k, v in r.items() if k != "patch_sha256"} for r in self.state()]
        (self.lab / "scorecard/filled/ab-t.json").write_text(json.dumps(rows[:4]))
        for n in (504, 505):
            shutil.rmtree(next((self.lab / "jobs").glob(f"awl-verify-{n}-*")))
            next((self.lab / "jobs/proxy").glob(f"awl-verify-{n}-*")).unlink()
        for name in ("old", "new"):
            self.patch(name).unlink()
        self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual(len(self.ran()), 8)
        self.assertIn("3 complete pairs of 3", self.ab("report")[1])

    def test_attempts_that_harbor_retries_are_kept_and_counted(self):
        self.outcomes(_501="retried")
        with mock.patch.object(ab, "LOOK", 0.05):
            self.assertEqual(self.ab("run")[0], 0)
        kept = self.lab / "jobs/attempts"
        self.assertEqual([p.name for p in kept.iterdir()], ["awl-verify-501-new"])  # nothing of a trial without a retry
        self.assertEqual({str(p.relative_to(kept)): p.read_text() for p in kept.rglob("*.log")},
                         {f"awl-verify-501-new/{n}/agent/awl.log": f"attempt {n}, last words" for n in (1, 2)})
        self.assertEqual([p for p in kept.rglob("*") if p.is_symlink()], [])
        self.assertEqual([r["retries"] for r in self.state()], [0, 2, 0, 0, 0, 0])
        text = self.ab("report")[1]
        head, new = (next(line for line in text.splitlines() if line.startswith(x)).split("|") for x in ("| Arm |", "| new |"))
        self.assertEqual(new[head.index(" Retries ")], " 2 ")
        self.assertIn("2 attempts that Harbor threw away and ran again: awl-verify-501-new", text)

    def test_the_task_text_stays_off_the_command_line(self):
        for body, ok in (
            ('file.write_bytes(instruction.encode())\n        await self.exec_as_agent(e, command="awl -p x")', True),
            ('await self.exec_as_agent(e, command=f"awl -p {shlex.quote(instruction)}")', False),
            ('text = shlex.quote(instruction)\n        cmd = "awl -p " + text\n        await self.exec_as_agent(e, command=cmd)', False),
            ('await e.exec("awl -p " + instruction)', False)):
            adapter = f"class Awl:\n    async def run(self, instruction, e, context):\n        {body}\n"
            self.assertEqual(ab.adapter_problem(adapter) is None, ok, body)
        self.assertIn("review adapter_problem", ab.adapter_problem("class Awl: pass\n"))
        file = self.lab / "awl/arena/harbor/awl_agent.py"
        file.write_text(ADAPTER.replace("'p=$(cat /instruction) && awl -p \"$p\"'", 'f"awl -p {instruction}"'))
        self.assertIn("puts the task text on the shell's command line", self.ab("run")[2])
        self.assertEqual(self.ran(), [])

    def test_env(self):
        binary = (self.lab / "old").read_bytes()
        for key, value, ok in (("AWL_THINK_MAX", "64", True), ("AWL_TB_DEADLINE", "on", True), ("AWL_PROFILE", "off", True),
                               ("AWL_TB_DEADLINE", "soon", False), ("AWL_PROFILE", "p.txt", False), ("AWL_THINK", "1", False),
                               ("AWL_SYSTEM", "p.txt", False), ("AWL_SANDBOX_NET", "on", False), ("AWL_KEY", "k", False),
                               ("AWL_REASONING", "low", False), ("TB_AGENT_CTX", "1", False)):
            self.assertEqual(ab.env_problem(key, value, ADAPTER, binary) is None, ok, (key, value))
        self.assertIsNotNone(ab.env_problem("AWL_THINK_MAX", "64", "env = {}", binary))


class Numbers(Lab):
    """Two experiments whose files lie in different places take the same job numbers."""

    def other(self, **change):
        folder = self.lab / "elsewhere"
        folder.mkdir(exist_ok=True)
        (folder / "exp.json").write_text(json.dumps({**self.exp, "name": "other", **change}))
        return str(folder / "exp.json")

    def claims(self):
        return sorted(int(p.name) for p in (self.lab / "jobs/claims").iterdir())

    def test_the_first_keeps_its_numbers_and_the_second_is_refused_before_anything_runs(self):
        ab.claim(self.exp, self.lab)  # as versus.py does when it writes the file
        other = self.other(first_job=505)
        for command in ("check", "run"):
            code, _, err = self.ab(command, other)
            self.assertEqual(code, 1)
            self.assertIn("job number 505 belongs to the experiment t. Take other numbers", err)
        self.assertEqual((self.ran(), self.claims()), ([], list(range(500, 506))))
        self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual(len(self.ran()), 6)
        self.assertEqual(self.ab("run", self.other(first_job=506))[0], 0)

    def test_a_check_claims_nothing_and_a_run_does(self):
        self.ab("check")
        self.assertFalse((self.lab / "jobs/claims").exists())
        self.ab("run")
        self.assertEqual(self.claims(), list(range(500, 506)))

    def test_a_race_is_lost_whole(self):
        """The other takes 503 after we looked."""
        real, looks = ab.claimed, []
        blind = lambda exp, lab: {} if not looks.append(1) and len(looks) == 1 else real(exp, lab)
        ab.claim({**self.exp, "name": "other", "first_job": 503, "tasks": ["x"]}, self.lab)
        with mock.patch.object(ab, "claimed", blind), self.assertRaisesRegex(ab.Refused, "503 to 504 belong to the experiment other"):
            ab.claim(self.exp, self.lab)
        self.assertGreater(len(looks), 1)
        self.assertEqual(self.claims(), [503, 504])

    def test_the_same_name_with_other_rules_is_another_experiment(self):
        self.exp.update(tasks=["x", "y"], rules=dict(rounds=1, text=["one"]))
        ab.claim(self.exp, self.lab)
        ab.claim(self.exp, self.lab)
        with self.assertRaisesRegex(ab.Refused, "another file of the same name"):
            ab.claim({**self.exp, "rules": dict(rounds=1, text=["two"])}, self.lab)

    def test_an_experiment_from_before_the_claims_has_its_numbers_too(self):
        self.ab("run")
        shutil.rmtree(self.lab / "jobs/claims")
        (self.lab / "scorecard/filled/t.json").write_text(json.dumps(self.exp))
        rows = self.state()[:2]
        (self.lab / "scorecard/filled/ab-t.json").write_text(json.dumps(rows))
        self.assertIn("job numbers 504 to 505 belong to the experiment t", self.ab("check", self.other(first_job=504))[2])
        self.assertEqual(self.ab("report")[0], 0)


class Run(Lab):
    def test_batch(self):
        self.outcomes(_501="500-last", _502="crash", _503="timeout", _504="500", _505="fail")
        code, _, err = self.ab("run")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual([r[:2] for r in self.ran()], [
            ["awl-verify-500-old", "x"], ["awl-verify-501-new", "x"], ["awl-verify-502-new", "y"],
            ["awl-verify-503-old", "y"], ["awl-verify-504-new", "x"], ["awl-verify-505-old", "x"]])
        old, new = self.ran()[0][2], self.ran()[1][2]
        self.assertNotIn("AWL_THINK_MAX", old)
        self.assertEqual(new["AWL_THINK_MAX"], "64")
        self.assertEqual((new["AWL_BIN"], new["AWL_REASONING"], new["AWL_MAX_TOKENS"], new["AWL_TB_URL"]),
                         (str(self.lab / "new"), "xhigh", "0", "http://secret-address/run/awl-verify-501-new"))
        rows = self.state()
        self.assertEqual([(r["status"], r["passed"], r["reason"]) for r in rows], [
            ("scored", 1, None), ("infra", None, "the model server failed the last request (status 500), 1 of 2 in all"),
            ("infra", None, "Harbor ended without a trial result"), ("timeout", 0, None), ("scored", 1, None), ("scored", 0, None)])
        self.assertEqual({k: rows[0][k] for k in ab.COUNTS}, dict(calls=2, tokens=90, seconds=3.0, prompt=3000, cached=1400))
        self.assertEqual((rows[0]["arm"], rows[0]["sha256"]), ("old", self.exp["arms"][0]["sha256"]))
        # A second run has nothing left to do, gaps included.
        self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual(len(self.ran()), 6)
        self.assertEqual(self.state(), rows)
        code, out, _ = self.ab("report")
        self.assertIn("1 complete pairs of 3", out)
        self.assertIn("| x | 1 | 0 / 1 | 0 / 0 | 2 / 2 | 90 / 90 |", out)
        self.assertIn("- old y awl-verify-503-old (timeout): 1", out)
        self.assertIn("- x: new solved, old did not (awl-verify-505-old, awl-verify-504-new)", out)
        # A miss whose grader could not download its tools is a gap, not a miss.
        failed = next((self.lab / "jobs/awl-verify-505-old").glob("*__*"))
        (failed / "verifier/ctrf.json").unlink()
        (failed / "verifier/test-stdout.txt").write_text("curl: (28) timed out")
        got = ab.refresh(rows[5], self.lab / "jobs")
        self.assertEqual((got["status"], got["passed"], got["reason"]), ("infra", None, "the verifier did not run"))
        # DeepSWE's graders never write that report, so there a verdict stands.
        file = failed / "result.json"
        file.write_text(file.read_text().replace("terminal-bench/x", "datacurve/x"))
        got = ab.refresh(rows[5], self.lab / "jobs")
        self.assertEqual((got["status"], got["passed"], got["reason"]), ("scored", 0, None))

    def test_the_names_of_failing_tests_stay_in_the_state_file(self):
        self.outcomes(_500="fail")
        self.assertNotIn("test_b", self.ab("run")[1])
        self.assertEqual(self.state()[0]["failed_tests"], ["test_b"])
        self.assertNotIn("test_b", self.ab("report")[1])

    def test_a_pass_that_nobody_can_check_is_a_gap(self):
        self.outcomes(_500="no-trajectory", _502="fail")
        self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual([(r["status"], r["passed"], r["reason"]) for r in self.state()[:3]],
                         [("infra", None, "a pass without a trajectory"), ("scored", 1, None), ("scored", 0, None)])
        self.assertIn("- awl-verify-500-old x: a pass without a trajectory", self.ab("report")[1])
        next((self.lab / "jobs/awl-verify-502-new").glob("*__*/agent/trajectory.json")).unlink()
        self.assertEqual(ab.refresh(self.state()[2], self.lab / "jobs")["status"], "scored")  # a miss needs no such check

    def test_leftovers_are_looked_for_once_and_not_in_the_machines_docker(self):
        self.ab("run")
        self.assertEqual((self.lab / "docker.log").read_text().splitlines().count("ps -q"), 1)
        self.assertEqual({x.split()[0] for x in (self.lab / "docker.log").read_text().splitlines()} - {"info"}, {"ps"})

    def test_resume_recovers_finished_trial(self):
        self.outcomes(_501="crash", _502="crash", _503="crash")
        code, _, err = self.ab("run")
        self.assertEqual((code, len(self.ran())), (1, 4))
        self.assertIn("3 infrastructure gaps in a row", err)
        # As if this script had died during trial 500: launched, finished on disk, never recorded.
        rows = self.state()
        rows[0] = {k: v for k, v in rows[0].items() if k in (*ab.IDENTITY, "job", "pair", "binary")}
        (self.lab / "scorecard/filled/ab-t.json").write_text(json.dumps(rows))
        self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual([r[0] for r in self.ran()[4:]], ["awl-verify-504-new", "awl-verify-505-old"])
        self.assertEqual((self.state()[0]["status"], self.state()[0]["calls"]), ("scored", 2))

    def test_changed_experiment_refused(self):
        self.ab("run")
        self.exp["arms"][1]["env"] = {"AWL_THINK_MAX": "65"}
        code, _, err = self.ab("run")
        self.assertEqual((code, len(self.ran())), (1, 6))
        self.assertIn("awl-verify-501-new was run with a different env", err)

    def test_slot_taken(self):
        with open(self.lab / "jobs/wide10.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn("another batch owns the model slot", self.ab("run")[2])
        self.assertEqual(self.ran(), [])

    def test_another_harbor_run_is_waited_for(self):
        naps = []
        with on_wait(lambda: naps.append(1)), mock.patch.object(ab, "other_harbor", lambda: len(naps) < 2):
            code, out, err = self.ab("run")
        self.assertEqual((code, err, len(self.ran()), len(naps)), (0, "", 6, 2))
        self.assertEqual(out.count("waiting before awl-verify-500-old: another harbor run is using the model slot\n"), 1)
        self.assertEqual((self.lab / "docker.log").read_text().splitlines().count("ps -q"), 1)  # leftovers are looked for once the other has ended

    def test_the_stop_file_ends_a_wait(self):
        stop = self.lab / "jobs/stop-t"
        with on_wait(stop.touch), mock.patch.object(ab, "other_harbor", return_value=True):
            self.assertEqual(self.ab("run")[2], "ab: stopped while it waited before awl-verify-500-old because of jobs/stop-t; remove that file and run again to go on\n")
        self.assertEqual(self.ran(), [])


class Wait(TestCase):
    def test_it_is_told_at_the_start_when_the_reason_changes_and_once_an_hour(self):
        clock = [0]
        with mock.patch.object(ab.time, "sleep", lambda s: clock.append(clock[-1] + s)), mock.patch.object(ab.time, "monotonic", lambda: clock[-1]), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            waited = ab.wait(lambda: "another run" if clock[-1] < 60 else "no answer" if clock[-1] < 9000 else None, "JOB", dict(name="t"), Path("/nowhere"))
            self.assertFalse(ab.wait(lambda: None, "JOB", dict(name="t"), Path("/nowhere")))
        self.assertEqual((waited, clock[-1]), (True, 9000))
        self.assertEqual([x.split(" ", 2)[2] for x in out.getvalue().splitlines()], [
            f"waiting before JOB: {x}. jobs/stop-t ends the wait and frees the server's network" for x in ("another run", "no answer", "no answer", "no answer")])

    def test_a_dead_proxy_is_not_waited_for(self):
        with mock.patch.object(ab, "answers", return_value="no answer"), mock.patch.object(ab, "reach", return_value=None) as reach:
            self.assertEqual(ab.away("m"), "no answer")
            reach.return_value = "model endpoint not reachable (URLError)"
            with self.assertRaisesRegex(ab.Refused, r"not reachable \(URLError\): the proxy or the relay is gone"):
                ab.away("m")


class Report(Lab):
    def test_many_tasks_per_job(self):
        jobs = self.lab / "jobs"
        # Prompt 10000 of which 5000 cached and 300 out: 5 + 1 + 1 = 7 units at 0.15:0.03:0.5.
        trial(jobs, "a", "x", "pass", 10, [call(5), call(11, 200, 10000, 5000, 300)])
        trial(jobs, "a", "y", "late-pass", 30, [call(31, 200, 10000, 5000, 300), call(45, 200, 10000, 5000, 300)])
        trial(jobs, "b", "x", "pass", 10, [call(11, 200, 2000, 1000, 240), call(12, 500, 0, 0, 0)])
        trial(jobs, "b", "y", "fail", 30, [call(31, 200, 5000, 0, 300)])
        trial(jobs, "c", "x", "pass", 10)
        trial(jobs, "c", "y", "noverdict", 30)
        rows = ab.job_rows(["a", "b", "c"], jobs)
        table = ab.board(rows, ["x", "y"], (0.15, 0.03, 0.5))
        self.assertEqual({k: round(v["cost"], 6) for k, v in table.items()}, {"a": 10.5, "b": 4.0, "c": 2.18})
        self.assertEqual([round(p, 6) for p in table["a"]["parts"]], [7.5, 1.5, 1.5])
        self.assertEqual(table["a"]["peak"], [10000, 10000])
        self.assertEqual({w: round(x, 2) for w, x in table["a"]["overall"].items()}, {0: 38.1, 50: 69.05, 70: 81.43, 100: 100})
        self.assertEqual({w: round(x, 2) for w, x in table["b"]["overall"].items()}, {0: 100, 50: 75, 70: 65, 100: 50})
        self.assertIsNone(table["c"]["overall"])
        out = self.ab("report", "--jobs", "A=a", "B=b", "--ref", "B")[1]
        self.assertIn("## A against B", out)
        self.assertIn("1 calls with a status other than 200: B x", out)
        self.assertIn("1 calls started after the agent's timeout or exit, counted in its cost: A y", out)
        self.assertIn("1 calls outside every trial (retried attempts), not counted: a", out)

    def test_overlapping_trials_refused(self):
        trial(self.lab / "jobs", "a", "x", start=10)
        trial(self.lab / "jobs", "a", "y", start=25)
        self.assertIn("trials overlap", self.ab("report", "--jobs", "a")[2])

    def test_one_label_two_binaries_refused(self):
        rows = []
        for n, (arm, sha) in enumerate([("control", "1"), ("new", "2"), ("control", "3"), ("new", "2")]):
            trial(self.lab / "jobs", f"j{n}", "x")
            rows.append(dict(job=f"j{n}", arm=arm, task="x", sha=sha))
        (self.lab / "rows.json").write_text(json.dumps(rows))
        code, _, err = self.ab("report", "--rows", str(self.lab / "rows.json"))
        self.assertEqual((code, err), (1, "ab: a label stands for more than one binary or setting: control: 1 {}, 3 {}\n"))

    def test_statistics(self):
        self.assertEqual([ab.sign_test(*x) for x in ((0, 0), (1, 1), (0, 5), (6, 0), (1, 7))],
                         [1.0, 1.0, 0.0625, 0.03125, 0.0703125])
        self.assertEqual(ab.interval([1, 2, 3, 4]), "no interval from 4, too few")
        self.assertEqual(ab.interval([-3] * 5), "-3.00, 95% interval [-3.00, -3.00]")
