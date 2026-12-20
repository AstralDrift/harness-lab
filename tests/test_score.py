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


if __name__ == "__main__":
    unittest.main()
