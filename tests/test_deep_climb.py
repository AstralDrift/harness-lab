"""Synthetic offline DeepSWE checkout. No Harbor, Docker, dataset or model required."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import ab
import climb

TASK = "toy-repository"
PROXY = {"HLAB_PROXY_IP": "172.22.0.4", "HLAB_PROXY": "http://172.22.0.4:18090"}
META = '[agent]\nnetwork_mode = "no-network"\n[verifier]\nnetwork_mode = "no-network"\n'


class DeepClimb(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lab = Path(tmp.name)
        self.repo = self.lab / "cache/deep-swe"
        self.task = self.repo / "tasks" / TASK
        self.task.mkdir(parents=True)
        (self.task / "task.toml").write_text(META)
        (self.lab / "cache/gateway-net.yaml").write_text("networks:\n  gw:\n    name: test-net\n")
        self.home = self.lab / "climb"
        self.home.mkdir()
        self.conf = dict(dataset="deepswe", tasks=[TASK], second=["second"], first_job=10, model="m", effort="xhigh")
        (self.home / "config.json").write_text(json.dumps(self.conf))
        self.c = SimpleNamespace(conf=self.conf, lab=self.lab, dir=self.home, s={"skip_jobs": []}, verify=mock.Mock())
        self.arms = [dict(label=name, binary=name, sha256="c"*64) for name in ("left", "right")]

    def test_schedule_preserves_offline_routing(self):
        path = self.home / "plan.json"
        climb.experiment(self.c, path, [TASK], self.arms)
        exp = ab.load(path, self.lab)
        trials = ab.plan(exp, "adapter")
        self.assertEqual([t.get("dataset") for t in trials], ["deepswe", "deepswe"])
        for t in trials:
            self.assertEqual(ab.task_folder(t, self.lab, TASK), self.task)
        self.assertEqual(ab.task_folder({}, self.lab, TASK), self.lab / "cache/terminal-bench-2-1/tasks" / TASK)

    def test_not_a_board_setup_or_reserved_task(self):
        path = self.home / "plan.json"
        exp = dict(name="run", dataset="deepswe", tasks=[TASK], arms=self.arms, first_job=10, model="m", effort="xhigh")
        for change in [dict(tasks=["../traversal"]), dict(setup="local-llm", effort="default"), dict(tasks=["helm-unified-manifest-stream"])]:
            path.write_text(json.dumps(exp | change))
            with self.assertRaises(ab.Refused):
                ab.load(path, self.lab)
        with mock.patch.object(ab, "read_list", return_value=[TASK]):
            path.write_text(json.dumps(exp))
            with self.assertRaises(ab.Refused):
                ab.load(path, self.lab)

    def test_fingerprint_and_answer_filter(self):
        fingerprint = lambda: climb.evaluator(self.home, self.lab, [TASK])
        before = fingerprint()
        (self.task / "instruction.md").write_text("Different prompt")
        self.assertNotEqual(before, fingerprint())
        private = self.task / "tests"
        private.mkdir()
        answer = "a" * 45
        (private / "toy").write_text(answer)
        self.assertIn(answer, climb.answers(self.lab, TASK, "", self.conf))
        self.assertNotIn(answer, climb.answers(self.lab, TASK, "", {}))

    def test_harbor_offline(self):
        trial = dict(dataset="deepswe", task=TASK, job="job", env={}, model="m", effort="xhigh", binary="toy")
        with mock.patch.dict(os.environ, PROXY), mock.patch.object(ab, "keep_attempts"), mock.patch.object(subprocess, "run") as run, tempfile.TemporaryFile() as lock:
            ab.launch(trial, self.lab, self.lab, lock)
            cmd = run.call_args.args[0]
            self.assertEqual(cmd[cmd.index("-p") + 1], str(self.repo / "tasks"))
            self.assertEqual(cmd[cmd.index("--allow-agent-host") + 1], PROXY["HLAB_PROXY_IP"])
            overlay = Path(cmd[cmd.index("--extra-docker-compose") + 1]).read_text()
            self.assertIn("harbor-docker-egress-control-sidecar:", overlay)
            self.assertIn("name: test-net", overlay)
            self.assertNotIn("  main:", overlay)
            with mock.patch.dict(os.environ, {"HLAB_PROXY_IP": "172.22.0.5"}), self.assertRaises(ab.Refused):
                ab.launch(trial, self.lab, self.lab, lock)
            self.assertEqual(run.call_count, 1)

    def test_validated_pin_and_network(self):
        git = lambda *args: subprocess.check_output(["git", "-C", self.repo, "-c", "user.name=test", "-c", "user.email=test@localhost", *args], text=True).strip()
        git("init", "-q")
        git("add", ".")
        git("commit", "-qm", "fixture")
        with self.assertRaises(ab.Refused):
            ab.validate_deep(self.lab, [TASK])
        with mock.patch.object(ab, "DEEP_PIN", git("rev-parse", "HEAD")):
            ab.validate_deep(self.lab, [TASK])
            (self.task / "task.toml").write_text(META.replace("no-network", "public"))
            with self.assertRaises(ab.Refused):
                ab.validate_deep(self.lab, [TASK])
            git("commit", "-qam", "unsafe fixture")
            with mock.patch.object(ab, "DEEP_PIN", git("rev-parse", "HEAD")), self.assertRaises(ab.Refused):
                ab.validate_deep(self.lab, [TASK])

    def test_only_first_development_cohort_in_evidence(self):
        conf = dict(self.conf, tasks=[TASK, "private-a", "private-b", "second"])
        with mock.patch.object(climb, "names", return_value={"private-a", "private-b"}):
            self.assertEqual(climb.evidence_tasks(conf), {TASK})

    def test_explicit_lists_required(self):
        with self.assertRaisesRegex(ab.Refused, "explicit"):
            climb.init(SimpleNamespace(rule="solves-v2", policy=None, dataset="deepswe", tasks=None, second_tasks=None, repeats=1))

    def test_no_confirm(self):
        with self.assertRaisesRegex(ab.Refused, "DeepSWE"):
            climb.confirm(self.c)
