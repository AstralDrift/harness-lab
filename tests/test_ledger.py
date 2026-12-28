import contextlib
import io
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ab
import ledger

PRICE = (1, 1, 1)  # cost is then prompt tokens / 1000


def rows(*pairs):
    """Pairs of (task, reference passed, candidate passed, reference units, candidate units)."""
    out = []
    for i, (task, *cells) in enumerate(pairs):
        for j, arm in enumerate(("old", "new")):
            out.append(dict(job=f"j{2 * i + j}-{arm}", pair=i, arm=arm, task=task, sha256=arm * 2, env={}, status="scored",
                            passed=cells[j], prompt=1000 * cells[2 + j], cached=0, tokens=0, window=[0, 86400 * (i + 1)]))
    return out


def decide(*pairs, confirm=()):
    got = ab.legacy_decide(rows(*pairs), "old", "new", PRICE, confirm)
    return got["verdict"], got["reason"]


class Rule(TestCase):
    def test_cheaper_with_equal_solves(self):
        pairs = [(t, 1, 1, 10, 6) for t in "abcdef"]
        self.assertEqual(decide(*pairs), ("accepted", "lower cost, no solve claim: pairs won 0, lost 0"))
        got = ab.legacy_decide(rows(*pairs), "old", "new", PRICE)
        self.assertEqual((got["cost"], got["cost_ci"], got["ci_over"]), ({"old": 60, "new": 36}, [-4.0, -4.0, -4.0], "tasks"))

    def test_guardrail_beats_a_saving(self):
        one, two = ([(t, 1, int(t not in lost), 10, 6) for t in "abcdef"] for lost in ("a", "ab"))
        self.assertEqual(decide(*one), ("accepted", "lower cost, no solve claim: pairs won 0, lost 1"))
        self.assertEqual(decide(*two), ("rejected", "solves guardrail: pairs won 0, lost 2"))

    def test_no_saving(self):
        self.assertEqual(decide(*[(t, 1, 1, 10, 6 if t in "abc" else 14) for t in "abcdef"]),
                         ("rejected", "no cost saving shown: the 95% interval reaches 0"))
        # Solves alone buy nothing off the confirm list.
        self.assertEqual(decide(*[(t, 0, 1, 10, 10) for t in "abcdef"])[0], "rejected")

    def test_cheap_failures_are_not_a_saving(self):
        pairs = [("a", 1, 1, 10, 11)] + [(t, 0, 0, 10, 2) for t in "bcdefghij"]
        self.assertEqual(decide(*pairs), ("rejected", "cheaper only where a trial failed"))

    def test_too_little_evidence(self):
        self.assertEqual(decide(*[(t, 1, 1, 10, 6) for t in "abcde"]), ("repeat", "5 complete pairs, the rule needs 6"))
        self.assertEqual(decide(*[(t, 1, 1, 10, 6) for t in "aabbcc"]), ("repeat", "cheaper on 3 tasks only, the rule needs 5"))

    def test_solve_claim_needs_the_whole_confirm_list(self):
        pairs = [(t, 0, 1, 10, 11) for t in "abcdef"]
        self.assertEqual(decide(*pairs, confirm="abcdef"),
                         ("accepted", "higher solve rate on the confirm list: pairs won 6, lost 0"))
        self.assertEqual(decide(*pairs, confirm="abcdefg")[0], "rejected")
        self.assertEqual(decide(*[(t, 0, 1, 10, 12) for t in "abcdef"], confirm="abcdef")[0], "rejected")


class Ledger(TestCase):
    def line(self, name, verdict):
        x = ledger.entry(name, "h", rows(*[(t, 1, 1, 10, 6) for t in "abcdef"]), "old", 12, "m", "e", PRICE)
        return dict(x, verdict=verdict)

    def test_entry(self):
        x = self.line("one", "accepted")
        self.assertEqual({k: x[k] for k in ("name", "finished", "reference", "candidate", "jobs", "gaps", "pairs", "solves")},
                         dict(name="one", finished="1970-01-07", reference=dict(label="old", sha256="oldold", env={}),
                              candidate=dict(label="new", sha256="newnew", env={}), jobs=["j0-old", "j11-new"], gaps=0,
                              pairs=6, solves={"old": 6, "new": 6}))

    def second(self, first, tasks="ghijkl", passed=1, **arm):
        got = [dict(r, **arm) if r["arm"] == "new" else r for r in rows(*[(t, 1, passed, 10, 6) for t in tasks])]
        return ledger.entry("two", "h", got, "old", 12, "m", "e", PRICE, first=first)

    def test_accepted_only_by_a_second_trial_on_other_tasks(self):
        first = ledger.entry("one", "h", rows(*[(t, 1, 1, 10, 6) for t in "abcdef"]), "old", 12, "m", "e", PRICE)
        self.assertEqual((first["verdict"], "confirms" in first), ("confirm", False))
        got = self.second(first)
        self.assertEqual((got["verdict"], got["confirms"], got["reason"]), ("accepted", "one", "lower cost, no solve claim: pairs won 0, lost 0"))
        got = self.second(first, passed=0)
        self.assertEqual((got["verdict"], got["confirms"]), ("rejected", "one"))

    def test_a_second_trial_needs_other_tasks_and_the_same_change(self):
        first = self.line("one", "confirm")
        for text, kw in (("one already used f; a second trial needs other tasks", dict(tasks="fghijk")), ("one compared other builds or settings", dict(sha256="other")),
                         ("one compared other builds or settings", dict(env={"AWL_CTX": "1"}))):
            with self.assertRaisesRegex(ab.Refused, text):
                self.second(first, **kw)
        # A task that gave no complete pair was still used.
        got = rows(*[(t, 1, 1, 10, 6) for t in "aghijkl"])
        got[0]["status"] = "infra"
        with self.assertRaisesRegex(ab.Refused, "already used a;"):
            ledger.entry("two", "h", got, "old", 14, "m", "e", PRICE, first=first)
        got = rows(*[(t, 1, 1, 10, 6) for t in "abcdefz"])
        got[-1]["status"] = "infra"
        first = ledger.entry("one", "h", got, "old", 14, "m", "e", PRICE)
        self.assertEqual((first["verdict"], first["tasks"]), ("confirm", list("abcdef")))
        with self.assertRaisesRegex(ab.Refused, "already used z;"):
            self.second(first, tasks="ghijkz")

    def test_which_line_can_be_confirmed(self):
        one, two = self.line("one", "confirm"), dict(self.line("two", "accepted"), confirms="one")
        self.assertEqual(ledger.first_trial([one], "one"), one)
        self.assertEqual(ledger.first_trial([self.line("old", "accepted")], "old")["name"], "old")  # from before the rule
        self.assertEqual(ledger.first_trial([one, dict(two, verdict="repeat")], "one"), one)
        for lines, name, text in (([one], "none", "not a first success"), ([self.line("no", "rejected")], "no", "not a first success"),
                                  ([one, two], "two", "not a first success"), ([one, two], "one", "already had its second trial"),
                                  ([one, dict(two, verdict="rejected")], "one", "already had its second trial")):
            with self.assertRaisesRegex(ab.Refused, text):
                ledger.first_trial(lines, name)

    def test_unfinished_refused(self):
        got = rows(("a", 1, 1, 10, 6))
        with self.assertRaisesRegex(ab.Refused, "2 of 4 trials started, 0 without"):
            ledger.entry("x", "h", got, "old", 4, "m", "e", PRICE)
        got[1]["status"] = "pending"
        with self.assertRaisesRegex(ab.Refused, "2 of 2 trials started, 1 without"):
            ledger.entry("x", "h", got, "old", 2, "m", "e", PRICE)

    def test_trials_that_do_not_belong_together_are_refused(self):
        six = [(t, 1, 1, 10, 6) for t in "abcdef"]
        for text, change in (("needs two arms", lambda got: got[3].update(arm="third")), ("more than one binary or setting", lambda got: got[3].update(sha256="other")),
                             ("does not pair with its neighbour", lambda got: got[3].update(task="z")), ("does not pair with its neighbour", lambda got: got[3].update(pair=0)),
                             ("no trial has a result", lambda got: [r.pop("window") for r in got])):
            got = rows(*six)
            change(got)
            with self.assertRaisesRegex(ab.Refused, text):
                ledger.entry("x", "h", got, "old", 12, "m", "e", PRICE)

    def test_append_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.jsonl"
            ledger.add(path, self.line("one", "accepted"))
            first = path.read_text()
            ledger.add(path, self.line("two", "rejected"))
            self.assertTrue(path.read_text().startswith(first))
            with self.assertRaisesRegex(ab.Refused, "two is already in the ledger"):
                ledger.add(path, self.line("two", "accepted"))
            self.assertEqual([x["name"] for x in ledger.read(path)], ["one", "two"])

    def test_show_and_plateau(self):
        last = lambda *verdicts: ledger.show([self.line(str(i), v) for i, v in enumerate(verdicts)]).splitlines()[-1]
        self.assertEqual(ledger.show([self.line("one", "accepted")]).splitlines()[2],
                         "| 1970-01-07 | one [cost-v1]: new against old | 6 | 6 | 6 / 6 | 0 / 0 | 60 / 36 | -40% | accepted | lower cost, no solve claim: pairs won 0, lost 0 |")
        swapped = dict(self.line("one", "accepted"), won=1, lost=2)  # totals alone can hide pairs that changed sides
        self.assertIn("| 6 / 6 | 1 / 2 |", ledger.show([swapped]))
        self.assertEqual(last("rejected", "accepted", "rejected", "repeat", "rejected"),
                         "2 rejected in a row since the last accepted change. Plateau at 3.")
        self.assertEqual(last("accepted", "rejected", "rejected", "rejected"),
                         "3 rejected in a row since the last accepted change. Plateau: write the STATUS section before trying another lever.")
        self.assertEqual(last("rejected", "confirm", "rejected"), "2 rejected in a row since the last accepted change. Plateau at 3.")
        one, two = self.line("one", "confirm"), dict(self.line("two", "rejected"), confirms="one")
        self.assertIn("Not accepted yet, waiting for a second trial on other tasks: one.", ledger.show([one]))
        self.assertNotIn("waiting for a second trial", ledger.show([one, two]))

    def test_committed_ledger(self):
        got = {x["name"]: (x["verdict"], x["pairs"], x["candidate"]["sha256"][:8]) for x in ledger.read(ledger.FILE)}
        self.assertEqual((got["simple041"], got["preserve041"]), (("accepted", 24, "1cf5f429"), ("rejected", 6, "21268f36")))

    def test_a_line_names_the_code_behind_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            lab, out = Path(tmp), Path(tmp) / "ledger.jsonl"
            self.assertIsNone(ledger.lab_commit(lab))
            git = ["git", "-c", "user.name=t", "-c", "user.email=t@localhost", "-C", tmp]
            (lab / "scripts").mkdir()
            (lab / "scripts/a.py").touch()
            for args in (["init", "-q"], ["add", "scripts"], ["commit", "-qm", "x"]):
                subprocess.run([*git, *args], check=True)
            self.assertRegex(ledger.lab_commit(lab), r"^[0-9a-f]{12}$")
            (lab / "scripts/a.py").write_text("changed")
            self.assertRegex(ledger.lab_commit(lab), r"^[0-9a-f]{12}-dirty$")
            got = [dict(r, version="0.4 (" + r["arm"] + ")", patch_sha256="p" + r["arm"]) for r in rows(*[(t, 1, 1, 10, 6) for t in "abcdef"])]
            exp = dict(name="x", tasks=list("abcdef"), arms=[dict(label="old")], model="m", effort="e")
            with mock.patch.object(ab, "measured", return_value=(exp, got)), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(ledger.main(["add", "x.json", "--hypothesis", "h", "--file", str(out)]), 0)
            line = ledger.read(out)[0]
            self.assertEqual((line["lab"], line["versions"], line["patches"]),
                             (ledger.lab_commit(), {"old": "0.4 (old)", "new": "0.4 (new)"}, {"old": "pold", "new": "pnew"}))

    def test_an_override_is_only_stricter(self):
        good, bad = ([(t, 1, 1, 10, cost) for t in "abcdef"] for cost in (6, 14))
        for pairs, verdict, ok in ((good, "repeat", True), (good, "rejected", True), (good, "confirm", False), (good[:3], "rejected", True),
                                   (good[:3], "confirm", False), (bad, "confirm", False), (bad, "repeat", False), (bad, "rejected", False)):
            with tempfile.TemporaryDirectory() as tmp:
                exp = dict(name="x", tasks=[p[0] for p in pairs], arms=[dict(label="old")], model="m", effort="e")
                with (mock.patch.object(ab, "measured", return_value=(exp, rows(*pairs))), contextlib.redirect_stdout(io.StringIO()),
                      contextlib.redirect_stderr(io.StringIO()) as err):
                    code = ledger.main(["add", "x.json", "--hypothesis", "h", "--file", f"{tmp}/l", "--verdict", verdict, "--reason", "r"])
                self.assertEqual((code, Path(f"{tmp}/l").exists()), (0, True) if ok else (1, False), (len(pairs), verdict))
                self.assertEqual("only be made stricter" in err.getvalue(), not ok)

    def test_both_trials_at_one_price(self):
        first = dict(self.line("one", "confirm"), price=[1, 0, 1])
        with self.assertRaisesRegex(ab.Refused, "one was judged at another price"):
            self.second(first)

    def test_override_needs_a_reason(self):
        for args in (["rejected"], ["accepted", "--reason", "it looks good"]):  # nobody can write "accepted" by hand
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                ledger.main(["add", "x.json", "--hypothesis", "h", "--verdict", *args])
