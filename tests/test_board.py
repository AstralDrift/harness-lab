import contextlib
import io
import sys
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import board
import split

QWEN, INKLING = ("Qwen/Qwen4-35B-A3B-FP8", "high"), ("thinkingmachines/Inkling-2-Mini", "max")


def trials(cell, harness, task, verdicts, tokens=(1000, 0, 0), benchmark="terminal-bench-2.1"):
    """One row per verdict letter: p(ass), f(ail)."""
    return [dict(model=cell[0], effort=cell[1], harness=harness, benchmark=benchmark, task=task, attempt=str(i + 1),
                 verdict="pass" if v == "p" else "fail", input_tokens=str(tokens[0]), cached_tokens=str(tokens[1]),
                 output_tokens=str(tokens[2]), cost_usd="0.5") for i, v in enumerate(verdicts)]


A, B = (board.TB, "a"), (board.TB, "b")


class PublicResults(TestCase):
    def test_scored_attempts_on_every_task(self):
        # 10000 prompt, 5000 cached, 300 out: 5 + 1 + 1 = 7 units.
        rows = trials(QWEN, "pi", "a", "pfp", (10000, 5000, 300)) + trials(QWEN, "pi", "b", "ff", (1000, 0, 0))
        rows += trials(QWEN, "goose", "a", "ppp")
        rows.append(dict(rows[0], attempt="", verdict="infra-excluded"))
        cell = board.read(rows)[QWEN]
        got = board.standings(cell, [A, B])
        self.assertEqual(list(got), ["pi"])  # goose has no attempt on b
        self.assertAlmostEqual(got["pi"]["score"], 1 / 3)
        self.assertAlmostEqual(got["pi"]["cost"], 4.0)
        self.assertAlmostEqual(got["pi"]["dollars"], 0.5)
        self.assertEqual(sorted(board.standings(cell, [A])), ["goose", "pi"])
        self.assertEqual((board.ceiling(cell, [A, B]), board.ceiling(cell, [B])), (1, 0))
        with self.assertRaises(ValueError):
            board.read(rows + rows[:1])

    def test_trial_without_tokens_is_scored_but_has_no_cost(self):
        rows = trials(QWEN, "pi", "a", "pf", (2000, 0, 0))
        rows[1].update(input_tokens="", cached_tokens="", output_tokens="", cost_usd="0.0")
        got = board.standings(board.read(rows)[QWEN], [A])["pi"]
        self.assertEqual((got["score"], got["cost"], got["dollars"]), (0.5, 2.0, 0.5))

    def test_ladder_order_macro_and_missing_harness(self):
        rows = trials(QWEN, "pi", "a", "ppf") + trials(QWEN, "goose", "a", "pff") + trials(INKLING, "pi", "a", "pff")
        rows += trials(QWEN, "pi", "s", "f", benchmark="deep-swe") + trials(QWEN, "goose", "s", "p", benchmark="deep-swe")
        cells = board.read(rows)
        rungs = board.ladder(cells, [[A]])
        self.assertEqual([(r["name"], round(r["best"], 3), r["leaders"], r["coverage"], r["partial"]) for r in rungs],
                         [("Inkling-2-Mini max", 0.333, ["pi"], "1/2", True), ("Qwen4-35B-A3B-FP8 high", 0.667, ["pi"], "2/2", False)])
        macro = board.ladder(cells, [[A], [(board.SWE, "s")]])
        self.assertEqual([(r["name"], round(r["best"], 3), r["leaders"]) for r in macro], [("Qwen4-35B-A3B-FP8 high", 0.667, ["goose"])])
        text = board.ladder_text("x", rungs)
        self.assertIn("| Inkling-2-Mini max | 1/2 INCOMPLETE | 33.3 | pi | 33.3 | - | - | - |", text)
        self.assertIn("| Qwen4-35B-A3B-FP8 high | 2/2 | 66.7 | pi | 50.0 | 33.3 | - | - |", text)

    def test_place_needs_a_strict_win(self):
        rungs = [dict(name=n, best=b) for n, b in (("low", 0.5), ("mid", 0.7), ("top", 0.9))]
        names = lambda score: [r and r["name"] for r in board.place(rungs, score)]
        self.assertEqual(names(0.7), ["low", "mid"])
        self.assertEqual(names(0.7 + 1e-13), ["low", "mid"])
        self.assertEqual(names(0.4), [None, "low"])
        self.assertEqual(names(1.0), ["top", None])

    def test_overall_and_local_row(self):
        rows = trials(QWEN, "pi", "a", "ppp", (4000, 0, 0)) + trials(QWEN, "goose", "a", "pff", (1000, 0, 0))
        cell = board.read(rows)[QWEN]
        marks = board.field(board.standings(cell, [A]))
        self.assertEqual({h: [round(x, 1) for x in m.values()] for h, m in marks.items()},
                         {"pi": [100.0, 77.5, 62.5, 25.0], "goose": [33.3, 53.3, 66.7, 100.0]})
        local = {"awl": dict(complete=True, score=1.0, cost=2.0, tasks=1, solves=1, trials=1),
                 "part": dict(complete=False, tasks=0)}
        text = board.detail_text("t", cell, [A], local)
        self.assertIn("| LOCAL awl, other model | 100.0 | 2 | - | 100.0 (#1) | 85.0 (#1) | 75.0 (#1) | 50.0 (#2) |", text)
        self.assertNotIn("LOCAL part", text)
        self.assertEqual(board.local_text(board.ladder({QWEN: cell}, [[A]]), local, ["a"]).splitlines()[1:],
                         ["- awl: 100.0% (1/1 trials, 2 units/trial). Clears no rung. Next: Qwen4-35B-A3B-FP8 high at 100.0.",
                          "- part: not placed, covers 0 of 1 tasks"])

    def test_changed_snapshot_refused(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(board.main(["--lab", "/nonexistent"]), 1)
        self.assertEqual(err.getvalue(), "board: missing or changed public snapshot, see README\n")


class Split(TestCase):
    def test_rule(self):
        rows = []
        for cell in split.CELLS:
            for task, verdicts in (("even", "pf"), ("solved", "pp"), ("never", "ff"), ("slow", "pf"), ("even2", "pf")):
                rows += trials(cell, "pi", task, verdicts)
        meta = {t: ("x", 7200 if t == "slow" else 900) for t in ("even", "solved", "never", "slow", "even2")}
        confirm, heldout, kept = split.choose(board.read(rows), list(meta), meta)
        self.assertEqual(kept, {"even": (1.0, 0.5), "even2": (1.0, 0.5)})
        self.assertEqual((len(confirm), len(heldout), sorted(confirm + heldout)), (1, 1, ["even", "even2"]))

    def test_deal_is_fixed_and_stratified(self):
        got = split.deal({"a1": "a", "a2": "a", "a3": "a", "b1": "b", "b2": "b", "c1": "c"}, seed="s")
        self.assertEqual(got, (["a2", "a3", "b1"], ["a1", "b2", "c1"]))
        self.assertEqual([sum(t[0] == "a" for t in part) for part in got], [2, 1])

    def test_frozen_lists_are_unseen(self):
        lists = {n: set(board.names(split.TASKS, n)) for n in ("confirm", "heldout", "all", *split.SEEN)}
        self.assertEqual((len(lists["confirm"]), len(lists["heldout"]), len(lists["all"])), (13, 13, 87))
        self.assertLessEqual(lists["confirm"] | lists["heldout"], lists["all"])
        self.assertFalse(lists["confirm"] & lists["heldout"])
        for name in split.SEEN:
            self.assertFalse((lists["confirm"] | lists["heldout"]) & lists[name], name)


class Anchor(TestCase):
    def test_a_range_from_what_pi_loses(self):
        tasks = [f"t{i}" for i in range(8)]
        rows = [r for t in tasks for r in trials(QWEN, "pi", t, "ppp") + trials(QWEN, "goose", t, "fff")]
        cell = board.read(rows)[QWEN]
        here = lambda awl, pi: [dict(arm=a, task=t, status="scored", passed=int(i < n)) for a, n in (("awl", awl), ("pi", pi)) for i, t in enumerate(tasks)]
        text = board.anchor_text(cell, "Q high", here(4, 4), tasks)
        self.assertIn("| t0 | 1/1 | 1/1 | 3/3 | 0/3 |", text)
        self.assertIn("pi scores +50.0 points more in public than here", text)
        self.assertIn("between 100.0% and 100.0% on these 8 tasks (95%, middle 100.0%), which is place 1 to 1", text)
        self.assertIn("not a score of awl", text)
        self.assertRegex(board.anchor_text(cell, "Q high", here(2, 6), tasks), r"between \d+\.\d% and \d+\.\d% on .* middle 50\.0%")
        self.assertIn("No estimate from 3 tasks", board.anchor_text(cell, "Q high", here(2, 6), tasks[:3]))
