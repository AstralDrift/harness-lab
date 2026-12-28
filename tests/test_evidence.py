"""Offline evidence provenance checks with real disposable job files."""
import os
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ab
import climb
import fake_trials
import ready


class Fresh(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        lab = self.lab = Path(tmp.name)
        jobs = lab / "jobs"
        task = climb.LOCAL_SPLITS[0].split(",")[0]
        fake_trials.trial(jobs, "run", task)
        self.path = next((jobs / "run").glob("*__*/agent/trajectory.json"))
        self.path.write_text(json.dumps(dict(agent=dict(name="awl"), steps=[])))
        self.adapter = lab / "adapter/arena/harbor/awl_agent.py"
        self.adapter.parent.mkdir(parents=True)
        self.adapter.write_text("adapter")
        self.c = SimpleNamespace(lab=lab, dir=lab, conf=dict(model="muse-glimmer-1.5", effort="xhigh", tasks=[task], second=[]),
                                 s=dict(ref=dict(sha256="a"*64), skip_jobs=[]))
        self.row = dict(job="run", closed=True, task=task, status="scored", sha256="a"*64, model="muse-glimmer-1.5",
                        effort="xhigh", adapter_sha256=ab.sha256(self.adapter), env={})
        self.state = lab / "scorecard/filled/ab-test.json"
        self.state.parent.mkdir(parents=True)

    def test_unknown_excluded_even_with_history(self):
        for show in (False, True):
            self.c.conf["historical_evidence"] = show
            self.assertEqual(len(climb.trials(self.c)), 0)

    def test_profile(self):
        self.assertEqual(ready.WINDOW, 262144)

    def test_current_only(self):
        with mock.patch.object(ab, "serving_id", return_value="f"*64):
            ab.stamp(self.row, self.lab / "jobs", "f"*64)
            self.state.write_text(json.dumps([self.row]))
            self.assertEqual(len(climb.trials(self.c)), 1)
            for field, bad in (("sha256", "b"*64), ("model", "other"), ("effort", "low"), ("adapter_sha256", "c"*64),
                               ("env", {"AWL_X": "1"}), ("serving_id", "d"*64)):
                self.state.write_text(json.dumps([dict(self.row, **{field: bad})]))
                self.assertEqual(len(climb.trials(self.c)), 0, field)
            self.c.conf["historical_evidence"] = True
            self.assertIn("Historical", climb.trials(self.c)[0][1]["provenance"])
            self.path.write_text(self.path.read_text() + " ")
            self.assertEqual(len(climb.trials(self.c)), 0)

    def test_deployment_settings_and_restart(self):
        model = self.row["model"]
        env = dict(HLAB_MODEL=model, HLAB_EFFORT="xhigh", HLAB_CTX="262144", HLAB_PROXY="http://proxy:80")
        engine = "-m toy.gguf -c 262144 -ctk f16 -ctv f16 --temp 1 --top-p 0.95"
        proxy = f"--model {model} --ctx 262144 --reasoning xhigh --port 80 --upstream http://toy-gateway:80"

        def identify(args, started="before"):
            def inspect(cmd, **kw):
                argv = {"hlab-proxy": proxy, "toy-gateway": "", "toy-engine": args}[cmd[2]]
                return "a"*64 + f" {started} true proxy, " + json.dumps(argv.split())
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(ab.subprocess, "check_output", inspect):
                return ab.serving_id(model, "xhigh")

        actual = identify(engine)
        self.assertRegex(actual, "^[a-f0-9]{64}$")
        self.assertNotEqual(actual, identify(engine, "after"))
        for key, replacement in (("toy", "other"), ("0.95", "0.9"), ("temp 1", "temp 0")):
            changed = identify(engine.replace(key, replacement))
            self.assertIsNotNone(changed)
            self.assertNotEqual(actual, changed)
        for bad in ("-ctv q8_0", "-ctk q8_0", "-c 4096", "--parallel 2"):
            self.assertIsNone(identify(engine + " " + bad))

    def test_request_override_or_changed_deployment(self):
        jobs = self.lab / "jobs"
        with mock.patch.object(ab, "serving_id", return_value="f"*64):
            ab.stamp(self.row, jobs, "e"*64)
            self.assertNotIn("serving_id", self.row)
            with mock.patch.object(ab, "proxy_log", return_value=[{"sent": {"temperature": 0}}]):
                ab.stamp(self.row, jobs, "f"*64)
                self.assertNotIn("serving_id", self.row)

    def test_second_stage_never_enters_history(self):
        self.c.conf.update(second=[self.row["task"]], historical_evidence=True)
        with mock.patch.object(ab, "serving_id", return_value="f"*64):
            ab.stamp(self.row, self.lab / "jobs", "f"*64)
            self.state.write_text(json.dumps([self.row]))
            self.assertEqual(climb.trials(self.c), [])

    def test_scoring_revalidates_artifacts_and_binary(self):
        task = self.row["task"]
        binary = self.lab / "toy"
        binary.write_bytes(b"test")
        arm = dict(label="a", binary=str(binary), sha256=ab.sha256(binary), env={})
        ab.source(arm).write_text("fixture")
        exp = dict(name="toy", tasks=[task], arms=[arm, dict(arm, label="b")], model=self.row["model"],
                   effort="xhigh", first_job=1, policy=ab.policy(dict(batch=8)))
        adapter = ab.sha256(self.adapter)
        t = ab.plan(exp, adapter)[0]
        row = dict(t, job="run", planned=t["job"], closed=True, status="scored", verified=True)
        def checked():
            return next(ab.checked_rows(exp, {t["job"]: row}, self.lab, adapter))["verified"]
        self.assertFalse(checked())
        with mock.patch.object(ab, "serving_id", return_value="a"*64):
            ab.stamp(row, self.lab / "jobs", "a"*64)
        # A valid trajectory copied from a different scheduled job cannot count.
        self.assertFalse(checked())
        jobs = self.lab / "jobs"
        def move(job):
            (jobs / row["job"]).rename(jobs / job)
            (jobs / "proxy" / (row["job"] + ".jsonl")).rename(jobs / "proxy" / (job + ".jsonl"))
            row["job"] = job
        move(t["job"])
        row.pop("planned")
        self.assertTrue(checked())
        move(t["job"] + "-again")
        row.update(planned=t["job"], first={"job": t["job"]})
        self.assertTrue(checked())
        row["first"]["job"] = "unrelated"
        self.assertFalse(checked())
        row["first"]["job"] = t["job"]
        binary.write_bytes(b"other")
        self.assertFalse(checked())
        binary.write_bytes(b"test")
        trajectory = next((jobs / row["job"]).glob("*__*/agent/trajectory.json"))
        trajectory.write_text(trajectory.read_text() + " ")
        self.assertFalse(checked())
