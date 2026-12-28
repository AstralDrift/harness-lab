import sys
import tempfile
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import decisions as d


class Replay(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.tree = self.home / "project"
        self.tree.mkdir()
        (self.tree / "source").write_text("before")
        self.cases = [dict(task=t, split=s, project=str(self.tree), question="Does order matter?",
                           answer="yes", was_right=r) for t, s in [("sample", "dev"), ("alternate", "once")] for r in (False, True)]

    def test_balance_and_task_split(self):
        d.freeze(self.cases)
        for cases in (self.cases[1:], self.cases + [dict(self.cases[0], split="once")]):
            with self.assertRaises(ValueError):
                d.freeze(cases)

    def test_fresh_snapshot_hidden_key_resume_and_harm(self):
        frozen = d.freeze(self.cases)
        calls = []
        def run(binary, tree, question):
            self.assertEqual(question, "Does order matter?")
            self.assertEqual((tree / "source").read_text(), "before")
            (tree / "source").write_text("edited")
            calls.append(binary)
            if len(calls) == 2:
                raise InterruptedError()
            return "yes" if binary == "a" else "open"
        args = (frozen, "once", ["a", "b"], self.home / "run", run)
        with self.assertRaises(InterruptedError):
            d.replay(*args)
        report = d.replay(*args)
        self.assertEqual(calls, list("abbba"))
        self.assertEqual((report["left_open"], report["harm"]), (2, 2))
        self.assertEqual(d.replay(*args), report)
        self.assertEqual(len(calls), 5)
        self.assertEqual(d.grade("no", "yes", "yes"), "fixed")
        self.assertEqual(d.grade("yes", "no", "yes"), "turned_wrong")
        self.assertEqual(d.grade("no", "no", "yes"), "still_wrong")
        (self.tree / "source").write_text("after")
        with self.assertRaises(ValueError):
            d.replay(frozen, "dev", ["a", "b"], self.home / "new", run)

    def test_once_cannot_move_to_another_run(self):
        from unittest.mock import patch
        arms = [self.home / x for x in ("old", "new")]
        for x in arms:
            x.write_text(x.name)
        with patch.object(d.misses, "PRIVATE", self.home), patch.object(d, "replay", return_value={}):
            d.paired(None, self.cases, "once", self.home / "one", arms, 1, "a")
            with self.assertRaises(ValueError):
                d.paired(None, self.cases, "once", self.home / "two", arms, 1, "a")
