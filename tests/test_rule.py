"""The accept rule over every combination of small results, not over chosen examples.

Six pairs, each one of twelve results: who solved it, and a candidate that cost much less, the same or a little more. The expected verdict is
worked out here from the text in skills/agent-optimisation/SKILL.md, "Accept rule", and shares no code with ab.legacy_decide.
"""
import sys
from collections import Counter
from functools import cache
from itertools import combinations_with_replacement, product
from math import comb
from pathlib import Path
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ab

COST = 10  # the reference's, in units of 1,000 tokens
CELLS = list(product((0, 1), (0, 1), (2, 10, 12)))  # reference solved, candidate solved, candidate's cost
real_bootstrap = ab.bootstrap


@cache
def slow(diffs):
    return real_bootstrap(list(diffs))


def decide(cells, tasks="abcdef", confirm=()):
    rows = [dict(job=f"{i}{arm}", pair=i, arm=arm, task=task, status="scored", passed=passed, prompt=1000 * cost, cached=0, tokens=0)
            for i, (task, (old, new, spent)) in enumerate(zip(tasks, cells)) for arm, passed, cost in (("old", old, COST), ("new", new, spent))]
    return ab.legacy_decide(rows, "old", "new", (1, 1, 1), confirm)["verdict"]


@cache
def reach(diffs):
    """The share of resamples of `diffs` (sorted) whose mean is 0 or more, exactly."""
    sums = Counter({0: 1})
    for _ in diffs:
        step = Counter()
        for total, n in sums.items():
            for d in diffs:
                step[total + d] += n
        sums = step
    return sum(n for total, n in sums.items() if total >= 0) / len(diffs) ** len(diffs)


def interval_side(diffs):
    """Whether the 95% interval of the mean reaches 0 from below; None when too close to call for 10,000 resamples."""
    share = reach(tuple(sorted(diffs)))
    return None if 0.02 < share < 0.03 else share > 0.025


def expected(cells, confirm):
    """Steps 2 to 6 of the rule, for six pairs on six tasks. None: too close to call."""
    won, lost = sum(b > a for a, b, _ in cells), sum(a > b for a, b, _ in cells)
    if lost >= won + 2:
        return "rejected"
    if confirm:
        n = won + lost
        sign = 2 * sum(comb(n, k) for k in range(lost + 1)) / 2 ** n if won > lost else 1
        above = interval_side([a - b for a, b, _ in cells])
        if sign < 0.05 and 10 * sum(c for *_, c in cells) <= 11 * COST * 6:
            if not above:
                return above if above is None else "accepted"
    dearer = interval_side([c - COST for *_, c in cells])
    if dearer is not False:
        return dearer and "rejected"
    if not any(a and b for a, b, _ in cells):
        return "rejected"
    extra = [c - COST if b else max(c - COST, 0) for a, b, c in cells if a]
    return "rejected" if sum(extra) > 0 else "accepted"


class Rule(TestCase):
    def setUp(self):
        p = mock.patch.object(ab, "bootstrap", lambda diffs: slow(tuple(sorted(diffs))))
        p.start()
        self.addCleanup(p.stop)

    def test_every_result_of_six_pairs(self):
        seen, close = Counter(), 0
        for cells in combinations_with_replacement(CELLS, 6):
            for confirm in ("", "abcdef"):
                want, got = expected(cells, confirm), decide(cells, confirm=confirm)
                close += want is None
                if want is not None and want != got:
                    self.fail(f"{got}, not {want}: {cells}, confirm list {confirm!r}")
                seen[got, confirm] += 1
        self.assertEqual(sum(seen.values()), 2 * comb(17, 6))
        self.assertEqual(close, 0)
        self.assertTrue(seen["accepted", ""] and seen["accepted", "abcdef"] > seen["accepted", ""])

    def test_a_cheaper_candidate_is_never_worse_off(self):
        for cells in combinations_with_replacement(CELLS, 6):
            if decide(cells) == "accepted":
                for i, (a, b, c) in enumerate(cells):
                    if c > 2:
                        self.assertEqual(decide((*cells[:i], (a, b, 10 if c == 12 else 2), *cells[i + 1:])), "accepted", (cells, i))

    def test_one_more_solve_never_costs_the_acceptance(self):
        for confirm in ("", "abcdef"):
            for cells in combinations_with_replacement(CELLS, 6):
                if decide(cells, confirm=confirm) == "accepted":
                    for i, (a, b, c) in enumerate(cells):
                        if not b:
                            more = (*cells[:i], (a, 1, c), *cells[i + 1:])
                            self.assertEqual(decide(more, confirm=confirm), "accepted", (cells, i, confirm))

    def test_cheaper_needs_a_pair_that_both_solved(self):
        for cells in combinations_with_replacement(CELLS, 6):
            if decide(cells) == "accepted":
                self.assertTrue(any(a and b for a, b, _ in cells), cells)

    def test_too_few_pairs_or_tasks_are_never_accepted(self):
        for n in range(6):
            for cells in combinations_with_replacement(CELLS, min(n, 3)):
                self.assertEqual(decide((cells * 6)[:n] if cells else ()), "repeat")
        for tasks in ("aaaaaa", "aabbcc", "abcdaa"):
            for cells in combinations_with_replacement(CELLS, 6):
                self.assertNotEqual(decide(cells, tasks, confirm="abcdef"), "accepted")
        self.assertEqual(decide([(1, 1, 2)] * 6, "abcdea"), "accepted")


if __name__ == "__main__":
    import unittest
    unittest.main()
