"""A favorable measurement is only a proposal until a separate review passes."""
import hashlib
import json
import sys
import tempfile
from pathlib import Path
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ab
import awl_draft
import climb

PLAN = dict(risk="Check whether a timeout loses pending edits", suite="test")
YES = dict(decision="approve", coverage="The pending queue is cleared only after acknowledgement.", reason="Pending edits survive the timeout.")
NO = dict(decision="reject", reason="A timeout discards pending edits.")


class Promotion(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        c = self.c = climb.Climb.__new__(climb.Climb)
        c.dir = c.home = c.lab = Path(tmp.name)
        c.dry = False
        c.conf = dict(name="offline", model="muse-glimmer-1.5", effort="xhigh", base="b"*40, policy=dict(version=2))
        c.s = dict(step=1, kind="step", phase="decide", first="first", repeat=0, ref=dict(sha256="a"*64),
                   accepted=[], rejected=0, since_stack=0, history=[], skip_jobs=[], plan=dict(lever="l", hypothesis="h"))
        c.values, c.withheld = [], climb.diffgate.NEVER
        c.tree = c.dir
        c.s["control"] = c.s["ref"]
        c.verify = mock.Mock()
        c.cand.mkdir(parents=True)
        (c.lab / "jobs").mkdir()
        (c.cand / "awl").write_bytes(b"new")
        self.patch = c.cand / "candidate.patch"
        self.patch.write_bytes(b"diff")
        binary = climb.digest(c.cand / "awl")
        source = hashlib.sha256(f"commit {c.conf['base']}\n".encode() + b"diff").hexdigest()
        self.line = dict(name="second", verdict="accepted", reason="more solves", confirms="first",
                         reference=dict(label="ref", sha256="a"*64), candidate=dict(label="new", sha256=binary),
                         patches=dict(new=source), cost=dict(ref=100, new=110), solves=dict(ref=2, new=6), pairs=6,
                         won=4, lost=0, gaps=0)
        c.ledger = c.dir / "ledger.jsonl"
        for name in ("first", "second"):
            (c.cand / (name + ".pairs")).write_text(name)
        self.line["evidence_sha256"] = climb.digest(c.cand / "second.pairs")
        c.ledger.write_text(json.dumps(dict(self.line, name="first", verdict="confirm", evidence_sha256=climb.digest(c.cand / "first.pairs"))) + "\n" + json.dumps(self.line) + "\n")
        for patcher in [mock.patch.object(climb, "git", return_value="Pinned rules"), mock.patch.object(climb, "judge", return_value=self.line), mock.patch.object(ab, "other_harbor", return_value=False)]:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_veto_preserves_reference(self):
        with mock.patch.object(awl_draft, "ask", return_value={"reject": "lost edit"}) as ask:
            climb.decide(self.c)
        self.assertEqual(self.c.s["ref"], dict(sha256="a"*64))
        self.assertFalse(self.c.s["accepted"])
        self.assertEqual(self.c.s["phase"], "explain")
        self.assertEqual(self.c.s["history"][0]["outcome"], "rejected")
        ask.assert_called_once()

    def test_decision_before_reference_write_and_recovery(self):
        c = self.c
        prior = json.dumps(c.s)
        raw = c.ledger.read_bytes()

        def check_ref(*args):
            self.assertEqual(c.s["ref"]["sha256"], "a"*64)
            self.assertFalse(c.s["accepted"])

        with mock.patch.object(awl_draft, "ask", side_effect=[PLAN, YES]) as ask, mock.patch.object(climb, "review_build", side_effect=check_ref) as build:
            climb.decide(c)
            self.assertEqual(len(c.s["accepted"]), 1)
            prompt = ask.call_args_list[0].args[2][1]["content"]
            for part in ("Pinned rules", "Hypothesis: h", "Diff:\ndiff"):
                self.assertIn(part, prompt)
            approved = c.s
            c.s = json.loads(prior)  # process died before the atomic state write
            climb.decide(c)
            self.assertEqual(c.s, approved)
            build.assert_called_once()
            self.assertEqual(ask.call_count, 2)
        self.assertEqual(raw, c.ledger.read_bytes())
        self.assertEqual(awl_draft.approved_stack(c, b"diff"), "test")
        (c.cand / "promotion.json").write_text("{}")
        with self.assertRaises(ab.Refused):
            awl_draft.approved_stack(c, b"diff")

    def test_rejection_after_retest_is_final(self):
        c = self.c
        prior = json.dumps(c.s)
        with mock.patch.object(awl_draft, "ask", side_effect=[PLAN, NO]) as ask, mock.patch.object(climb, "review_build") as build:
            for _ in range(2):
                c.s = json.loads(prior)
                climb.decide(c)
                self.assertEqual(c.s["ref"]["sha256"], "a"*64)
                self.assertEqual(c.s["rejected"], 1)
                self.assertEqual(c.s["since_stack"], 0)
            self.assertEqual(ask.call_count, 2)
            build.assert_called_once()

    def test_malformed_or_failed_review_never_promotes(self):
        c = self.c
        with mock.patch.object(awl_draft, "ask", side_effect=[{}, PLAN]), mock.patch.object(climb, "review_build", side_effect=awl_draft.ReviewRejected("rebuild mismatch")):
            with self.assertRaises(ab.Refused):
                climb.decide(c)
            self.assertEqual(c.s["phase"], "decide")
            climb.decide(c)
            self.assertEqual(c.s["phase"], "explain")
            self.assertFalse(c.s["accepted"])
            self.assertEqual(c.s["ref"]["sha256"], "a"*64)

    def test_changed_artifact_before_or_during_review(self):
        c = self.c
        self.patch.write_bytes(b"substitution")
        with mock.patch.object(awl_draft, "ask", side_effect=[PLAN, YES]) as ask:
            with self.assertRaises(ab.Refused):
                climb.decide(c)
            ask.assert_not_called()
            self.patch.write_bytes(b"diff")
            with mock.patch.object(climb, "review_build", side_effect=lambda *a: self.patch.write_bytes(b"changed")), self.assertRaises(ab.Refused):
                climb.decide(c)
        self.assertFalse(c.s["accepted"])
        self.assertEqual(c.s["ref"]["sha256"], "a"*64)

    def test_busy_has_no_vote_or_duplicate_measurement(self):
        with mock.patch.object(ab, "other_harbor", return_value=True), self.assertRaises(climb.Busy):
            climb.decide(self.c)
        self.assertEqual(self.c.s["measurements"], [])
        self.assertEqual(self.c.s["ref"]["sha256"], "a"*64)

    def test_missing_coverage_blocks_approval(self):
        with mock.patch.object(awl_draft, "ask", side_effect=[PLAN, dict(decision="approve", reason="Looks fine to me.")]), \
                mock.patch.object(climb, "review_build"), self.assertRaises(ab.Refused):
            climb.decide(self.c)
        self.assertEqual(self.c.s["accepted"], [])

    def test_measurement_changes_invalidate_approval(self):
        with mock.patch.object(awl_draft, "ask", side_effect=[PLAN, YES]), mock.patch.object(climb, "review_build"):
            climb.decide(self.c)
        (self.c.cand / "first.pairs").write_bytes(b"other")
        with self.assertRaises(ab.Refused):
            awl_draft.approved_stack(self.c, b"diff")

    def test_second_round_never_visible_even_in_history(self):
        h = dict(reason="sensitive result", measurements=["early", "sensitive second"], first_count=1)
        shown = climb.visible_history(h, True)
        self.assertEqual(shown["measurements"], ["early"])
        self.assertNotIn("sensitive", str(shown))
        self.assertNotIn("early", str(climb.visible_history(h, False)))

    def test_approval_binds_reported_solves_even_with_unchanged_pair_files(self):
        with mock.patch.object(awl_draft, "ask", side_effect=[PLAN, YES]), mock.patch.object(climb, "review_build"):
            climb.decide(self.c)
        records = climb.ledger.read(self.c.ledger)
        records[0]["solves"]["new"] -= 1
        self.c.ledger.write_text("".join(json.dumps(line) + "\n" for line in records))
        with self.assertRaises(ab.Refused):
            awl_draft.approved_stack(self.c, b"diff")

    def test_frozen_bundle_cannot_change_after_gate(self):
        c = self.c
        c.conf.update(policy={"mode": "bundle"}, bundle_sha256=hashlib.sha256(b"original").hexdigest())
        with mock.patch.object(awl_draft, "ask", side_effect=[PLAN, YES]), mock.patch.object(climb, "review_build"):
            with self.assertRaisesRegex(ab.Refused, "frozen bundle"):
                climb.decide(c)
        self.assertFalse(c.s["accepted"])

    def test_bundle_binary_must_survive_between_looks(self):
        c = self.c
        c.conf.update(policy={"mode": "bundle"}, bundle_sha256=climb.digest(self.patch))
        binary = c.cand / "awl"
        c.s["bundle_binary_sha256"] = climb.digest(binary)
        climb.keep_source(binary, c.conf["base"], "diff")
        climb.verify_bundle(c)
        binary.write_bytes(b"other")
        climb.keep_source(binary, c.conf["base"], "diff")
        with self.assertRaisesRegex(ab.Refused, "binary changed"):
            climb.verify_bundle(c)
