import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import score


def trial(job, name, task, reward=None, exc=None, version="1.0", tokens=(0, 0)):
    d = job / name
    d.mkdir(parents=True)
    r = {
        "task_name": task,
        "trial_name": name,
        "agent_info": {"name": "pi", "version": version},
        "agent_result": {"n_input_tokens": tokens[0], "n_output_tokens": tokens[1]},
        "verifier_result": {"rewards": {"reward": reward}} if reward is not None else None,
        "exception_info": {"exception_type": exc} if exc else None,
        "started_at": "2026-12-19T10:00:00Z",
        "finished_at": "2026-12-19T10:10:00Z",
    }
    (d / "result.json").write_text(json.dumps(r))


class Score(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_proxy_outage_is_unranked(self):
        job = self.root / "light-glimmer-openhands-sdk"
        trial(job, "attempt", "terminal-bench/fix-git", reward=0)
        self.assertEqual(score.load_job(job, proxy_dir=self.root).gaps(), ["fix-git"])
        log = self.root / (job.name + ".jsonl")
        log.write_text('{"status":599,"cut":true}\n' * 45)
        failed = score.load_job(job, proxy_dir=self.root)
        self.assertEqual(failed.gaps(), ["fix-git"])
        self.assertIsNone(failed.mean())
        self.assertIsNone(score.paired_bootstrap(failed.task_scores(), {"fix-git": 1}))
        with log.open("a") as f:
            f.write('{"status":200,"cut":false}\n')
        self.assertEqual(score.load_job(job, proxy_dir=self.root).mean(), 0)

    def test_deepswe_task_names(self):
        job = self.root / "deepswe-sample"
        trial(job, "attempt", "datacurve/etree-xml-diff-patch", reward=1)
        self.assertEqual(score.load_job(job).task_scores(), {"etree-xml-diff-patch": 1})

    def test_serial_trials_do_not_share_replies(self):
        job = self.root / "smoke-glimmer-oppi"
        for name, minute in [("a", 0), ("b", 2)]:
            trial(job, name, name, reward=1)
            path = job / name / "result.json"
            result = json.loads(path.read_text())
            result["agent_execution"] = {
                "started_at": f"2026-12-19T10:0{minute}:00Z",
                "finished_at": f"2026-12-19T10:0{minute}:59Z",
            }
            path.write_text(json.dumps(result))
        rows = [{"t0": score._ts("2026-12-19T10:00:10Z"), "status": 200, "model_s": 2},
                {"t0": score._ts("2026-12-19T10:02:10Z"), "status": 599, "model_s": 0.03}]
        (self.root / (job.name + ".jsonl")).write_text("\n".join(map(json.dumps, rows)))
        measured = score.load_job(job, proxy_dir=self.root)
        self.assertEqual(measured.task_scores(), {"a": 1})
        self.assertEqual(measured.gaps(), ["b"])
        self.assertEqual(measured.model_s(), 2.03)

    def test_outcome_rules(self):
        job = self.root / "light-glimmer-pi"
        trial(job, "a__1", "a", reward=1.0)
        trial(job, "b__1", "b", reward=0.0, exc="AgentTimeoutError")
        trial(job, "c__1", "c", reward=1.0, exc="AgentTimeoutError")  # verifier passed after the timeout
        trial(job, "d__1", "d", exc="AgentTimeoutError")  # timeout, no verdict: a scored 0
        trial(job, "e__1", "e", exc="RuntimeError")  # infrastructure: no verdict, not scored
        trial(job, "f__1", "f", reward=1.0)
        s = score.load_job(job, invalid={"f__1"})
        self.assertEqual(s.task_scores(), {"a": 1.0, "b": 0.0, "c": 1.0, "d": 0.0})
        self.assertEqual(sorted(s.gaps()), ["e", "f"])
        self.assertEqual(s.mean(), 0.5)
        self.assertEqual(s.exceptions, {"AgentTimeoutError": 3, "RuntimeError": 1})

    def test_three_attempts_and_reliability(self):
        job = self.root / "tb-glimmer-pi"
        for i, rew in enumerate([1, 1, 1]):
            trial(job, f"a__{i}", "a", reward=rew)
        for i, rew in enumerate([1, 0, 0]):
            trial(job, f"b__{i}", "b", reward=rew)
        trial(job, "c__0", "c", reward=1)
        trial(job, "c__1", "c", reward=1)
        trial(job, "c__2", "c", reward=0, version="2.0")  # another build: fills the slot, not reliability
        s = score.load_job(job)
        self.assertEqual(s.task_scores(), {"a": 1.0, "b": 1 / 3, "c": 2 / 3})
        self.assertAlmostEqual(s.mean(), (1 + 1 / 3 + 2 / 3) / 3)
        rel = s.reliability()
        self.assertEqual(rel["tasks"], 2)
        self.assertAlmostEqual(rel["mean"], (1 + 1 / 3) / 2)
        self.assertEqual(rel["all"], 0.5)
        self.assertEqual(rel["any"], 1.0)

    def test_ranked_only_on_full_list(self):
        job = self.root / "light-glimmer-pi"
        trial(job, "a__1", "a", reward=1)
        trial(job, "b__1", "b", exc="CancelledError")
        s = score.load_job(job)
        self.assertFalse(s.ranked(["a", "b"]))
        self.assertTrue(s.ranked(["a"]))

    def test_tokens_prefer_proxy_log(self):
        job = self.root / "light-glimmer-awl"
        trial(job, "a__1", "a", reward=1, tokens=(10, 2))
        self.assertEqual(score.load_job(job).tokens(), {"prompt": 10, "completion": 2, "cached": 0, "source": "harbor"})
        proxy = self.root / "proxy"
        proxy.mkdir()
        rows = [{"status": 200, "prompt_tokens": 100, "completion_tokens": 7, "cached_tokens": 60},
                {"status": 200, "prompt_tokens": 50, "completion_tokens": 3, "cached_tokens": 0}]
        (proxy / "light-glimmer-awl.jsonl").write_text("\n".join(map(json.dumps, rows)))
        self.assertEqual(score.load_job(job, proxy_dir=proxy).tokens(),
                         {"prompt": 150, "completion": 10, "cached": 60, "source": "proxy"})

    def test_paired_bootstrap(self):
        tie = score.paired_bootstrap({"a": 1, "b": 0, "c": 1, "d": 0}, {"a": 0, "b": 1, "c": 1, "d": 0})
        self.assertEqual(tie["diff"], 0.0)
        self.assertEqual(tie["verdict"], "tie")
        ahead = score.paired_bootstrap({t: 1 for t in "abcdefghij"}, {t: 0 for t in "abcdefghij"})
        self.assertEqual(ahead["diff"], 1.0)
        self.assertEqual(ahead["verdict"], "ahead")
        self.assertEqual((ahead["lo"], ahead["hi"]), (1.0, 1.0))

    def edit(self, job, name, **fields):
        path = job / name / "result.json"
        path.write_text(json.dumps(dict(json.loads(path.read_text()), **fields)))

    def cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            score.main([str(a) for a in args])
        return out.getvalue()

    def test_verifier_that_never_ran_is_a_gap(self):
        """d165-t1-b constraints-scheduling: uv failed to download, test.sh still wrote reward 0."""
        job = self.root / "wide10-pi"
        broken = "curl: (28) SSL connection timeout\n/tests/test.sh: line 19: uvx: command not found\n"
        for name, stdout, report in [("a", broken, False), ("b", "1 failed", True),
                                     ("c", broken, True), ("d", "python: not found", False)]:
            trial(job, name, name, reward=0)
            (job / name / "verifier").mkdir()
            (job / name / "verifier/test-stdout.txt").write_text(stdout)
            if report:
                (job / name / "verifier/ctrf.json").write_text("{}")
        trial(job, "e", "datacurve/e", reward=0)  # DeepSWE's graders never write that report
        (job / "e/verifier").mkdir()
        (job / "e/verifier/test-stdout.txt").write_text(broken)
        s = score.load_job(job)
        self.assertEqual(s.gaps(), ["a"])
        self.assertEqual(s.task_scores(), {"b": 0, "c": 0, "d": 0, "e": 0})
        self.assertEqual(s.unscored["a"], ["verifier did not run"])

    def test_timeout_during_one_endless_reply_is_a_failure(self):
        """A served reply cut by the deadline is the harness's timeout, not a proxy outage."""
        job = self.root / "wide10-glimmer-awl"
        trial(job, "a", "a", reward=0, exc="AgentTimeoutError")
        log = self.root / (job.name + ".jsonl")
        log.write_text('{"status":200,"cut":true,"completion_tokens":193045}')
        self.assertEqual(score.load_job(job, proxy_dir=self.root).task_scores(), {"a": 0})
        log.write_text('{"status":200,"cut":true,"completion_tokens":0}')
        self.assertEqual(score.load_job(job, proxy_dir=self.root).gaps(), ["a"])

    def test_calls_of_discarded_and_late_attempts(self):
        """Harbor deletes a retried attempt's directory, the proxy log keeps its calls."""
        job = self.root / "wide10-glimmer-pi"
        trial(job, "a", "a", reward=1, exc="AgentTimeoutError")
        self.edit(job, "a", agent_execution={"started_at": "2026-12-19T10:01:00Z",
                                             "finished_at": "2026-12-19T10:08:00Z"})
        rows = [{"t0": score._ts(f"2026-12-19T{t}Z"), "status": 200, "completion_tokens": n, "model_s": 1}
                for t, n in [("09:50:00", 100), ("10:02:00", 10), ("10:09:00", 1), ("10:11:00", 5)]]
        (self.root / (job.name + ".jsonl")).write_text("\n".join(map(json.dumps, rows)))
        s = score.load_job(job, proxy_dir=self.root)
        self.assertEqual(len(s.discarded_rows), 1)
        self.assertEqual(s.tokens()["completion"], 16)  # the 10:11 call belongs to a trial still running
        self.assertEqual(s.model_s(), 3)
        self.assertEqual(s.late, {"a": 1})

    def test_unknown_cached_tokens_are_not_zero(self):
        job = self.root / "light-glimmer-awl"
        trial(job, "a", "a", reward=1)
        log = self.root / (job.name + ".jsonl")
        log.write_text('{"status":200,"cached_tokens":5}\n{"status":200,"cached_tokens":null}')
        self.assertIsNone(score.load_job(job, proxy_dir=self.root).tokens()["cached"])

    def test_different_cpu_policies_get_no_verdict(self):
        jobs = []
        for arm, policy, reward in [("pi", "auto", 0), ("awl", "ignore", 1)]:
            jobs.append(self.root / f"wide20-{arm}")
            for t in "abcdefgh":
                trial(jobs[-1], t, t, reward=reward)
                self.edit(jobs[-1], t, config={"environment": {"cpu_enforcement_policy": policy}})
        args = [*jobs, "--ref", jobs[0]]
        row = json.loads(self.cli(*args, "--json"))["jobs"][1]
        self.assertEqual(row["cpu"], ["ignore"])
        self.assertEqual(row["vs_ref"]["verdict"], "not comparable (CPU policy)")
        self.assertIn("CPU policy differs", self.cli(*args))

    def test_unfinished_job_is_not_ranked(self):
        job = self.root / "wide20-pi"
        trial(job, "a__1", "a", reward=1)
        (job / "result.json").write_text(json.dumps({"n_total_trials": 3, "finished_at": None}))
        (self.root / "tasks.txt").write_text("a\n")
        row = json.loads(self.cli(job, "--tasks", self.root / "tasks.txt", "--json"))["jobs"][0]
        self.assertEqual((row["unfinished"], row["ranked"]), (2, False))
        self.assertIn("2 trials unfinished", self.cli(job))

    def test_task_list_bounds_the_mean_and_names_gaps(self):
        job = self.root / "mixed-pi"
        trial(job, "a", "a", reward=0)
        trial(job, "extra", "extra", reward=1)
        (self.root / "tasks.txt").write_text("a\nb\n")
        row = json.loads(self.cli(job, "--tasks", self.root / "tasks.txt", "--json"))["jobs"][0]
        self.assertEqual((row["mean"], row["tasks_scored"], row["gaps"]), (0, 1, ["b"]))

    def log(self, job, *rows):
        (self.root / (job.name + ".jsonl")).write_text("\n\n".join(json.dumps({"status": 200, "t0": score._ts(f"2026-12-19T{t}Z"), **row}) for t, row in rows))

    def test_a_reply_counts_from_the_agents_first_second_to_its_last(self):
        job = self.root / "wide10-glimmer-pi"
        trial(job, "a", "a", reward=1)
        self.edit(job, "a", agent_execution={"started_at": "2026-12-19T10:01:00Z", "finished_at": "2026-12-19T10:08:00Z"})
        for at, found, late in (("10:00:59", {}, {}), ("10:01:00", {"a": 1}, {}), ("10:08:00", {"a": 1}, {}), ("10:08:01", {}, {"a": 1}), ("10:10:00", {}, {"a": 1})):
            self.log(job, (at, {}))
            s = score.load_job(job, proxy_dir=self.root)
            self.assertEqual((s.task_scores(), s.late), (found, late), at)
            self.assertEqual(s.exceptions, {} if found else {"ProxyUnavailable": 1}, at)
        self.log(job, ("10:02:00", {}))
        with open(self.root / (job.name + ".jsonl"), "a") as f:
            f.write('\n{"status":200}\n')  # an older proxy wrote no times: counted, but in no window
        s = score.load_job(job, proxy_dir=self.root)
        self.assertEqual((s.task_scores(), s.late, len(s.proxy_rows), s.discarded_rows), ({"a": 1}, {}, 2, []))

    def test_calls_at_the_edge_of_a_trial_are_its_own(self):
        job = self.root / "wide10-pi"
        for name, hour in (("a", 10), ("b", 12)):
            trial(job, name, name, reward=1)
            self.edit(job, name, started_at=f"2026-12-19T{hour}:00:00Z", finished_at=f"2026-12-19T{hour}:10:00Z")
        self.log(job, *((t, {"completion_tokens": n}) for t, n in (("10:00:00", 1), ("10:10:00", 2), ("10:10:01", 4), ("11:59:59", None), ("12:00:00", 16), ("12:10:00", 32))))
        s = score.load_job(job, proxy_dir=self.root)
        self.assertEqual(([r["completion_tokens"] for r in s.discarded_rows], s.tokens()["completion"], s.late), ([4, None], 51, {}))
        self.assertEqual(s.wall_s(), 2 * 3600 + 600)
        row = json.loads(self.cli(job, "--json"))["jobs"][0]
        self.assertEqual(row["wall_s"], 7800)

    def test_the_reasons_for_gaps_are_counted(self):
        job = self.root / "wide10-pi"
        for name in "ab":
            trial(job, name, name, reward=0)
            (job / name / "verifier").mkdir()
            (job / name / "verifier/test-stdout.txt").write_text("curl: (28) SSL connection timeout\n")
        trial(job, "c", "c", exc="RuntimeError")
        trial(job, "d", "d")
        s = score.load_job(job)
        self.assertEqual(s.exceptions, {"VerifierSetupFailed": 2, "RuntimeError": 1})
        self.assertEqual((s.unscored["c"], s.unscored["d"]), (["RuntimeError"], ["no verdict"]))
        self.log(job, ("10:00:00", {"cut": True}))
        s = score.load_job(job, proxy_dir=self.root)
        self.assertEqual(s.exceptions, {"ProxyUnavailable": 2, "RuntimeError": 1})
        self.assertEqual((s.unscored["c"], s.unscored["d"]), (["RuntimeError"], ["no verdict"]))

    def test_partial_solves_and_builds(self):
        job = self.root / "wide10-pi"
        for name, reward, version in (("a__1", 0.99, "1"), ("a__2", 1, "2"), ("b__1", 1, "2")):
            trial(job, name, name[0], reward=reward, version=version, tokens=(10, 1))
        s = score.load_job(job)
        self.assertEqual((s.task_scores(), s.versions, s.tokens()["prompt"]), ({"a": 0.5, "b": 1}, {"1": 1, "2": 2}, 30))
        self.assertEqual(s.reliability(), {"tasks": 0, "mean": None, "all": None, "any": None, "version": "2"})
        self.assertEqual((s.mean(["b", "elsewhere"]), s.mean(["elsewhere"])), (1, None))

    def test_the_verdict_against_a_reference(self):
        """Every resample of equal differences is that difference, so the interval is a point."""
        same = lambda x: dict.fromkeys("abcd", x)
        for a, b, verdict in ((1, 0, "ahead"), (0, 1, "behind"), (1, 1, "tie")):
            got = score.paired_bootstrap(same(a), same(b))
            self.assertEqual((got["tasks"], got["diff"], got["lo"], got["hi"], got["verdict"]), (4, a - b, a - b, a - b, verdict))
        # One win in three tasks: 8 resamples of 27 hold none of it, 1 of 27 holds only it.
        got = score.paired_bootstrap({"a": 1, "b": 0, "c": 0}, dict.fromkeys("abc", 0))
        self.assertEqual((got["lo"], got["hi"], got["verdict"]), (0, 1, "tie"))
        # Ten tasks, five won: the 2.5% points of a binomial with n = 10 and p = 0.5.
        got = score.paired_bootstrap({t: t < "f" for t in "abcdefghij"}, dict.fromkeys("abcdefghij", 0))
        self.assertEqual((got["lo"], got["hi"], got["verdict"]), (0.2, 0.8, "ahead"))

    def test_the_reference_need_not_come_first(self):
        jobs = [self.root / f"wide10-{x}" for x in ("awl", "goose", "pi")]
        for job, reward in zip(jobs, (1, 1, 0)):
            trial(job, "a", "a", reward=reward)
        rows = json.loads(self.cli(*jobs, "--ref", jobs[2], "--json"))["jobs"]
        self.assertEqual([r.get("vs_ref", {}).get("diff") for r in rows], [1, 1, None])

    def test_replies_without_token_counts_add_nothing(self):
        job = self.root / "wide10-pi"
        trial(job, "a", "a", reward=1)
        self.edit(job, "a", agent_result={"n_input_tokens": 9, "n_output_tokens": None, "n_cache_tokens": 5})
        self.assertEqual(score.load_job(job).tokens(), {"prompt": 9, "completion": 0, "cached": 5, "source": "harbor"})
        self.log(job, ("10:00:00", {"prompt_tokens": None, "completion_tokens": None}), ("10:01:00", {}))
        self.assertEqual(score.load_job(job, proxy_dir=self.root).tokens(), {"prompt": 0, "completion": 0, "cached": 0, "source": "proxy"})

    def test_the_printed_table(self):
        jobs = [self.root / "wide10-pi", self.root / "wide10-awl"]
        for job, rewards in zip(jobs, ((1, 0, 0, 0), (1, 1, 1, 1))):
            for t, reward in zip("abcd", rewards):
                trial(job, t, t, reward=reward, tokens=(10, 1))
        trial(jobs[1], "e", "e", exc="RuntimeError")
        out = self.cli(*jobs, "--ref", jobs[0])
        head, line, pi, awl = (x.split("|")[1:-1] for x in out.splitlines() if x.startswith("|"))
        self.assertEqual({len(x) for x in (head, line, pi, awl)}, {17})
        self.assertEqual([x.strip() for x in pi], ["wide10-pi", "pi", "4", "0", "25.0", "25.0", "-", "0", "-", "-", "40", "4", "harbor", "0", "None", "600", "-"])
        self.assertEqual([x.strip() for x in awl][:7], ["wide10-awl", "pi", "4", "1", "100.0", "100.0", "-"])
        self.assertRegex(awl[-1], r"^ \+75\.0 \[\+25\.0, \+100\.0\] ahead $")
        self.assertIn("wide10-awl: exceptions {'RuntimeError': 1}; gaps ['e']", out)
        for text in ("wide10-pi: exceptions", "discarded attempts", "calls after the agent", "CPU policy"):
            self.assertNotIn(text, out)
        (self.root / "tasks.txt").write_text("a\nb\n")
        self.assertIn("| True |", self.cli(jobs[0], "--tasks", self.root / "tasks.txt"))

    def test_mixed_cpu_policies_within_both_jobs_get_no_verdict(self):
        jobs = [self.root / "wide10-pi", self.root / "wide10-awl"]
        for policies, verdict in ((("auto", "ignore"), "not comparable (CPU policy)"), (("auto", "auto"), "tie")):
            for job in jobs:
                for t, policy in zip("ab", policies):
                    if not (job / t).exists():
                        trial(job, t, t, reward=1)
                    self.edit(job, t, config={"environment": {"cpu_enforcement_policy": policy}})
            self.assertEqual(json.loads(self.cli(*jobs, "--ref", jobs[0], "--json"))["jobs"][1]["vs_ref"]["verdict"], verdict)


if __name__ == "__main__":
    unittest.main()
