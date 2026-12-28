import json
import sys
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import misses
import fake_trials


class Misses(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        fake_trials.trial(self.root, "trial", "sample", "fail")
        self.result = next(self.root.glob("trial/*/result.json"))
        self.note = dict(behavior="Empty collections were handled inconsistently.")
        self.analysis = dict(decision="Assumed ordering was stable.", known="Only current behavior was checked.",
                             cause="guess", confidence="medium")

    def test_one_per_miss(self):
        path = misses.record(self.root, self.result, self.note, self.analysis)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("sample", json.dumps(misses.view(json.loads(path.read_text()))))
        with self.assertRaises(FileExistsError):
            misses.record(self.root, self.result, self.note, self.analysis)

    def test_boundary(self):
        with patch.object(misses, "reserved", return_value={"sample"}), self.assertRaises(ValueError):
            misses.record(self.root, self.result, self.note, self.analysis)
        for note in [dict(self.note, tests="raw"), dict(behavior="assert result == 123"), dict(behavior="sample")]:
            with self.assertRaises(ValueError):
                misses.record(self.root, self.result, note, self.analysis)
        for kind in ("pass", "noverdict"):
            fake_trials.trial(self.root, kind, "sample", kind)
            with self.assertRaises(ValueError):
                misses.record(self.root, next(self.root.glob(kind + "/*/result.json")), self.note, self.analysis)
