import json
import subprocess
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
        self.result = self.awl("trial")
        # The task's hidden files, as the dataset's checkout holds them.
        dataset = self.root / "dataset"
        tests = dataset / "tasks/sample/tests"
        tests.mkdir(parents=True)
        (tests / "test_outputs.py").write_text("def test_a():\n    fail('the ledger keeps duplicate rows after merging')\n")
        for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@localhost", "commit", "-qm", "x"]):
            subprocess.run(["git", "-C", str(dataset), *args], check=True)
        self.note = dict(behavior="Empty collections were handled inconsistently.")
        self.analysis = dict(decision="Assumed ordering was stable.", known="Only current behavior was checked.",
                             cause="guess", confidence="medium")

    def awl(self, job):
        result = next(self.root.glob(job + "/*/result.json"))
        (result.parent / "config.json").write_text(json.dumps({"task": {"path": str(self.root / "dataset/tasks/sample")}}))
        (result.parent / "agent/trajectory.json").write_text('{"agent": {"name": "awl"}, "steps": []}')
        return result

    def record(self, result, note):
        return misses.record(self.root, result, note, self.analysis)

    def test_one_per_miss(self):
        path = self.record(self.result, self.note)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("sample", json.dumps(misses.view(json.loads(path.read_text()))))
        with self.assertRaises(FileExistsError):
            self.record(self.result, self.note)

    def refused(self, why, result, note):
        with self.assertRaisesRegex(ValueError, why):
            self.record(result, note)
        self.assertFalse((self.root / "misses").exists())

    def test_boundary(self):
        with patch.object(misses, "reserved", return_value={"sample"}):
            self.refused("ineligible", self.result, self.note)
        self.refused("only behavior", self.result, dict(self.note, tests="raw"))
        for kind in ("pass", "noverdict"):
            fake_trials.trial(self.root, kind, "sample", kind)
            self.refused("completed graded miss", self.awl(kind), self.note)

    def test_code_and_values_are_refused(self):
        for text in ("assert the result", "sample", "It returned 12 rows.", "parseHeader ignores empty input.", "Calling sorted(items) lost rows.",
                     'It must say "Not Found" then.', "It must say 'missing' then.", "The option config.timeout was ignored."):
            self.refused("plain behavior", self.result, dict(behavior=text))
        misses.plain("It didn't keep the caller's order (see the request).", [])

    def test_words_of_the_hidden_tests_are_refused(self):
        self.refused("own words", self.result, dict(behavior="The ledger keeps duplicate rows after merging."))
        subprocess.run(["rm", "-r", str(self.root / "dataset")], check=True)
        self.refused("nothing can be compared", self.result, self.note)

    def test_only_a_graded_run_of_awl(self):
        verifier = self.result.parent / "verifier"
        (verifier / "test-stdout.txt").write_text("curl: (28) timed out")
        (verifier / "ctrf.json").rename(verifier / "kept")
        self.refused("never ran", self.result, self.note)
        (verifier / "kept").rename(verifier / "ctrf.json")
        (self.result.parent / "agent/trajectory.json").write_text('{"agent": {"name": "other"}}')
        self.refused("not a run of awl", self.result, self.note)
