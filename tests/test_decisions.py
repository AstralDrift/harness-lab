import contextlib
import shutil
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import climb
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
                           answer=a, was_right=r) for t, s in [("sample", "dev"), ("alternate", "once")]
                      for r, a in ((False, "yes"), (True, "yes"), (True, "no"))]

    def freeze(self, cases):
        return d.freeze(cases, lambda task: self.home / "dataset" / task)

    def test_balance_and_task_split(self):
        self.freeze(self.cases)
        for cases in (self.cases[1:], self.cases + [dict(self.cases[0], split="once")]):
            with self.assertRaises(ValueError):
                self.freeze(cases)

    def test_one_answer_for_everything_cannot_pass(self):
        with self.assertRaisesRegex(ValueError, "always giving one answer"):
            self.freeze([x for x in self.cases if x["answer"] == "yes"])

    def test_one_answer_fails_also_when_unchanged_awl_misses_the_controls(self):
        for i, (old, new) in enumerate((("open", "yes"), ("open", "no"), ("no", "yes"), ("yes", "no"))):
            got = d.replay(self.freeze(self.cases), "dev", ["a", "b"], self.home / str(i), lambda b, *x: old if b == "a" else new)
            self.assertFalse(got["passed"], (old, new, got))

    def test_leaving_everything_open_cannot_pass(self):
        for old in ("yes", "no", "open"):
            got = d.replay(self.freeze(self.cases), "dev", ["a", "b"], self.home / old, lambda b, *x: old if b == "a" else "open")
            self.assertEqual((got["passed"], got["fixed"]), (False, 0))

    def test_only_a_past_mistake_counts_as_fixed(self):
        answers = dict(a=iter(("no", "no", "no")), b=iter(("no", "yes", "no")))  # the mistake stays; unchanged awl slips on one control
        got = d.replay(self.freeze(self.cases), "dev", ["a", "b"], self.home / "slip", lambda b, *x: next(answers[b]))
        self.assertEqual((got["fixed"], got["kept_right"], got["harm"], got["passed"]), (0, 2, 0, False))

    def test_stops_when_the_mistakes_left_are_too_few(self):
        got = d.replay(self.freeze(self.cases), "dev", ["a", "b"], self.home / "few", lambda b, *x: "no", early=True)
        self.assertEqual((got["pairs"], got["passed"]), (1, False))

    def test_a_change_that_fixed_something_is_also_asked_the_previous_successes(self):
        cases = self.freeze([self.cases[0], dict(self.cases[0], answer="no"), *self.cases[1:]])
        got = d.replay(cases, "dev", ["a", "b"], self.home / "part", lambda b, *x: "open" if b == "a" else "yes", minimum=2, early=True)
        self.assertEqual((got["fixed"], got["harm"]), (1, 1))

    def test_question_names_code_but_no_task(self):
        ask = lambda q: self.freeze([dict(x, question=q) for x in self.cases])
        ask("Does `limit=0` in parse_header() mean no limit?")
        for q in ("Is this sample right?", "Will the grader read it?", "Is " + next(iter(d.misses.reserved())) + " like it?"):
            with self.assertRaisesRegex(ValueError, "names no task"):
                ask(q)

    def test_project_with_the_graders_files_is_refused(self):
        hidden = self.home / "dataset/sample/tests/test.patch"
        hidden.parent.mkdir(parents=True)
        hidden.write_text("+++ b/test_order\n+    assert order(rows) == list(rows)\n")
        self.freeze(self.cases)
        (self.tree / "test_order").write_text("def test():\n    assert order(rows) == list(rows)\n")
        with self.assertRaisesRegex(ValueError, "tests or solution"):
            self.freeze(self.cases)

    def test_unclear_reply_is_open(self):
        file = self.tree / ".decision"
        self.assertEqual(d.answer(self.tree), "open")
        for text, want in (("Yes.\n", "yes"), ("no", "no"), ("maybe", "open"), ("yes, because the project says so", "open"), ("yes " * 40, "open")):
            file.write_text(text)
            self.assertEqual(d.answer(self.tree), want)

    def test_fresh_snapshot_hidden_key_resume_and_harm(self):
        frozen = self.freeze([x for x in self.cases if x["answer"] == "yes"] + [x for x in self.cases if x["answer"] == "no"])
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
        self.assertEqual(calls, list("abbbaab"))
        self.assertEqual((report["left_open"], report["harm"]), (3, 3))
        self.assertEqual(d.replay(*args), report)
        self.assertEqual(len(calls), 7)
        self.assertEqual(d.grade("no", "yes", "yes"), "fixed")
        self.assertEqual(d.grade("yes", "no", "yes"), "turned_wrong")
        self.assertEqual(d.grade("no", "no", "yes"), "still_wrong")
        (self.tree / "source").write_text("after")
        with self.assertRaises(ValueError):
            d.replay(frozen, "dev", ["a", "b"], self.home / "new", run)

    def test_once_is_asked_once(self):
        arms = [self.home / x for x in ("old", "new")]
        for x in arms:
            x.write_text(x.name)
        asked = []
        def lookup(c, binary, tree, question):
            asked.append(binary)
            return "yes"
        c = SimpleNamespace(lab=self.home, dir=self.home / "climb", conf=dict(model="m", effort="e"), dry=False)
        with (patch.object(d.misses, "PRIVATE", self.home / "private"), patch.object(d, "lookup", lookup),
              patch.object(d.ab, "serving_id", lambda *a: "a"), patch.object(climb, "slot", lambda lab: contextlib.nullcontext())):
            run = lambda folder: d.paired(c, self.freeze(self.cases), "once", self.home / folder, arms, 1, "a")
            first = run("climb/once")
            count = len(asked)
            shutil.rmtree(self.home / "climb", ignore_errors=True)
            self.assertEqual(run("climb/once"), first)
            self.assertEqual(len(asked), count)
            with self.assertRaises(d.Used):
                run("other/once")

    def one(self, local, serving="a", folder="dev"):
        """The development set with a stand-in for awl's run."""
        arms = [self.home / x for x in ("old", "new")]
        for x in arms:
            x.write_text(x.name)
        c = SimpleNamespace(lab=self.home, dir=self.home / "climb", conf=dict(model="m", effort="e"), dry=False)
        with (patch.object(d, "local", local), patch.object(d.ab, "serving_id", serving if callable(serving) else lambda *a: serving), patch.object(d.ab, "reach", lambda model: None),
              patch.object(climb, "slot", lambda lab: contextlib.nullcontext())):
            return d.paired(c, self.freeze(self.cases), "dev", self.home / folder, arms, 1, "a")

    def test_an_answer_given_before_a_crash_stands(self):
        asked = []
        def local(c, binary, tree, prompt, **kw):
            asked.append(binary.name)
            (tree / ".decision").write_text("yes" if binary.name == "old" else "no")
            if binary.name == "new":
                raise climb.Infra("awl exited with 1")
        self.assertEqual(self.one(local)["harm"], 1)
        self.assertEqual(asked, ["old", "new"])

    def test_an_answer_is_not_asked_again_when_the_machine_hiccups(self):
        for i, stopped in enumerate((False, True)):
            asked, away = [], []
            def local(c, binary, tree, prompt, **kw):
                asked.append(binary.name)
                (tree / ".decision").write_text("yes" if binary.name == "old" else "no")
                if binary.name == "new" and stopped:
                    raise climb.Busy("another harbor run started")
                away.append(binary.name == "new")
            serving = lambda *a: None if away and away.pop() else "a"  # it cannot be read once, right after the answer
            self.assertEqual(self.one(local, serving=serving, folder=f"hiccup{i}")["harm"], 1)
            self.assertEqual(asked, ["old", "new"])

    def test_a_server_that_died_is_not_an_open_answer(self):
        tries = []
        def local(c, binary, tree, prompt, **kw):
            tries.append(1)
            raise climb.Infra("awl exited with 1")
        with self.assertRaisesRegex(climb.Infra, "serving"):  # the proxy still answers, and the engine behind it is gone
            self.one(local, serving=lambda *a: None if tries else "a", folder="dead")
        self.assertFalse(list((self.home / "dead").glob("0-*.json")))

    def test_each_try_gets_a_fresh_project(self):
        seen = []
        def local(c, binary, tree, prompt, **kw):
            seen.append((tree / "source").read_text())
            (tree / "source").write_text("half done")
            raise climb.Infra("awl exited with 1")
        self.assertFalse(self.one(local)["passed"])
        self.assertEqual(set(seen), {"before"})

    def test_server_gone_waits_and_server_changed_ends(self):
        with self.assertRaises(climb.Infra):
            self.one(None, serving=None, folder="gone")
        with self.assertRaises(d.Moved):
            self.one(None, serving="b", folder="moved")

    def test_stop_keeps_a_finished_answer(self):
        arms = [self.home / x for x in ("old", "new")]
        for x in arms:
            x.write_text(x.name)
        c = SimpleNamespace(lab=self.home, dir=self.home / "climb", conf=dict(model="m", effort="e"), dry=False)
        c.dir.mkdir()
        asked = []
        def lookup(c, binary, tree, question):
            asked.append(question)
            if len(asked) == 1:
                (c.dir / "STOP").touch()
            return "yes"
        with (patch.object(d, "lookup", lookup), patch.object(d.ab, "serving_id", lambda *a: "a"),
              patch.object(climb, "slot", lambda lab: contextlib.nullcontext())):
            run = lambda: d.paired(c, self.freeze(self.cases), "dev", self.home / "dev", arms, 1, "a")
            with self.assertRaisesRegex(d.ab.Refused, "stop file"):
                run()
            (c.dir / "STOP").unlink()
            run()
            self.assertEqual(len(asked), 2)  # the mistake is out of reach after its pair, and no lookup was repeated

    def test_awl_that_fails_twice_leaves_the_decision_open(self):
        """Else a change that crashes or hangs would be asked until it answers, and its failures would count for nothing."""
        arms = [self.home / x for x in ("old", "new")]
        for x in arms:
            x.write_text(x.name)
        c = SimpleNamespace(lab=self.home, dir=self.home / "climb", conf=dict(model="m", effort="e"), dry=False)
        keys = iter(("yes", "yes", "no"))  # what unchanged awl says: right each time
        def local(c, binary, tree, prompt, **kw):
            if binary == arms[1]:
                raise climb.Infra("awl exited with 9")
            (tree / ".decision").write_text(next(keys))
        with (patch.object(d, "local", local), patch.object(d.ab, "serving_id", lambda *a: "a"),
              patch.object(climb, "slot", lambda lab: contextlib.nullcontext()), patch.object(d.ab, "reach", lambda model: None)):
            got = d.paired(c, self.freeze(self.cases), "dev", self.home / "dev", arms, 1, "a")
            self.assertEqual((got["harm"], got["left_open"], got["passed"]), (1, 1, False))
            self.assertEqual(len((self.home / "dev/failed.jsonl").read_text().splitlines()), 2)
            with patch.object(d.ab, "reach", lambda model: "no answer from the model"), self.assertRaisesRegex(climb.Infra, "no answer"):
                d.paired(c, self.freeze(self.cases), "dev", self.home / "away", arms[::-1], 1, "a")
