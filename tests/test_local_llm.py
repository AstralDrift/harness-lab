"""The public local model board's setup: what each harness is started with, the second try, the stop file and the board's scores."""
import asyncio
import contextlib
import io
import json
import os
import subprocess
import tempfile
import types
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
from test_ab import Lab

TOML = '[environment]\ncpus = {}\nmemory_mb = {}\n'


class Setup(Lab):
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

    def test_the_stop_file_ends_it_between_two_tasks(self):
        stop = self.lab / f"jobs/stop-{self.exp['name']}"
        stop.touch()
        self.assertIn("stopped between two tasks", self.ab("run")[2])
        self.assertFalse((self.lab / "ran.jsonl").exists())
        stop.unlink()
        self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual(len(self.ran()), 4)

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


class History(Setup):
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
        self.assertEqual(self.installed("strip"), ["own install", board_setup.STRIP])
        (self.lab / "bin/harbor").write_text((self.lab / "bin/harbor").read_text().replace(
            'with open("ran.jsonl"', 'open("history", "a").write(os.environ["HLAB_HISTORY"] + " ")\nwith open("ran.jsonl"'))
        self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual((self.lab / "history").read_text(), "keep " * 4)  # Terminal-Bench, awl and Pi alike
        with mock.patch.object(board_setup, "SWE", self.lab / "swe"):
            (self.lab / "swe/tasks/made-up").mkdir(parents=True)
            self.assertEqual([board_setup.history(t) for t in ("made-up", "x")], ["strip", "keep"])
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
    def test_only_this_experiments_containers_go(self):
        said = "aaa t__1__env /lab/jobs/awl-verify-500-awl/t__1/agent \nbbb t__1__env \nccc other__2__env /lab/jobs/awl-verify-50-awl/o__2/agent \nddd  /home \n"
        sent = []

        def run(cmd, **_):
            sent.append(cmd)
            return types.SimpleNamespace(stdout="aaa bbb ccc ddd" if cmd[1] == "ps" else said)
        with mock.patch.object(ab.subprocess, "run", run), contextlib.redirect_stdout(io.StringIO()):
            ab.clear_leftovers([dict(job="awl-verify-500-awl")], Path("/lab/jobs"))
        self.assertEqual([c[-1] for c in sent if c[1] == "rm"], ["aaa", "bbb"])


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
        self.assertNotIn("not run again", text(88, ["awl", "pi"], None))
        self.assertNotIn("60 pairs", text(88, ["awl", "pi"], None))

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
        near(tb, (73.86, 64.5, 83.2))
        near(swe, (64.6, 55.4, 72.8))
        near(index.index(tb, swe), (69.25, 62.7, 75.4))

    def text(self, solved, n=88):
        known = board_setup.read(board_setup.LISTS["wide20"])
        tasks = known + [f"n{i}" for i in range(68)]
        rows = [dict(task=t, status="scored", passed=int(i < solved)) for i, t in enumerate(tasks[:n])]
        return index.score_text(rows, {"tb": tasks})

    def test_the_words_follow_from_the_numbers(self):
        text = self.text(68)
        self.assertIn("| Terminal-Bench 2.1, 88 tasks | 77.3 |", text)
        self.assertIn("of these, the 68 awl was not developed with | 70.6 |", text)
        self.assertIn("too close to call", text)
        self.assertIn("more than luck explains", self.text(80))
        self.assertIn("No score before all have run", self.text(20, 20))

    def test_the_tasks_awl_never_saw_have_a_line_of_their_own(self):
        rows = [dict(task=f"n{i}", status="scored", passed=int(i >= 44)) for i in range(88)]
        tasks = [f"n{i}" for i in range(88)]
        said = lambda known: index.score_text(rows, {"tb": tasks}, known=known)
        self.assertIn("of these, the 44 awl had never been run on | 100.0 |", said({t: int(i < 44) for i, t in enumerate(tasks)}))
        self.assertIn("only 5 tasks that awl had never been run on, 5 solved", said({t: int(i < 83) for i, t in enumerate(tasks)}))
        self.assertIn("there is no task that awl had never been run on", said(dict.fromkeys(tasks, 2)))

    def test_a_task_without_a_verdict_is_not_solved(self):
        rows = [dict(task=f"n{i}", status="infra" if i < 4 else "scored", passed=None if i < 4 else 1) for i in range(88)]
        text = index.score_text(rows, {"tb": [f"n{i}" for i in range(88)]})
        self.assertIn("| 95.5 |", text)
        self.assertIn("only 84 tasks have a verdict", text)

    def test_a_cause_that_was_filled_in_stays(self):
        row = dict(task="t", job="j", status="infra", passed=None, reason="r", calls=3, tokens=5, agent_s=60, failed_tests=["a"])
        first = index.failures_text([row], Path("/"))
        self.assertIn("| t | j | no verdict: r | 3 | 0 | 5 | 1.0 | 1 | ? |", first)
        again = index.failures_text([row], Path("/"), first.replace("| ? |", "| looped on a build |"))
        self.assertIn("| 1 | looped on a build |", again)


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

    def test_refusals(self):
        for args, why in ((["a", "--setup", "local-llm", "--set", "tb"], "awl needs the first two"), (["a", "--setup", "local-llm", "--harness", "pi"], "--set or --tasks"),
                          (["a", "b", "c", "--set", "tb"], "go with --setup"),
                          (["a", "b", "c", "--setup", "local-llm", "--set", "tb", "--env", "AWL_CTX=1"], "takes no --env")):
            code, text = self.call(*args, "--first-job", "1")
            self.assertEqual(code, 2)
            self.assertIn(why, text)
