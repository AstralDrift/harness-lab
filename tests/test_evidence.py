"""Offline evidence provenance checks with real disposable job files."""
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
