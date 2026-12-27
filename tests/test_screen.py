"""A discovery is never authority to replace the reference."""
import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import paired_rule as rule


class Screen(TestCase):
    def test_impossible_cohorts(self):
        for n in (5, 6):
            with self.assertRaises(ValueError):
                rule.validate_schedule(rule.Plan(batch=n*3), list(range(n))*3)
        rule.validate_schedule(rule.Plan(batch=7), list(range(7)))

    def test_discover_cannot_accept(self):
        plan = rule.Plan(batch=8, mode="discover")
        result = rule.decide([rule.Pair(str(i), 0, 1) for i in range(8)], plan)
        self.assertEqual(result["verdict"], "shortlisted")

    def test_consistency_matters(self):
        self.assertLess(rule.flip_tail([3]*6 + [-1]), rule.flip_tail([1]*6 + [-3]))

    def test_only_second_stage_needs_significance(self):
        rows = [rule.Pair(str(i), 0, int(i < 2)) for i in range(24)]
        plan = rule.Plan(batch=24, mode="bundle")
        self.assertEqual(rule.decide(rows, plan)["verdict"], "confirm")
        self.assertEqual(rule.decide(rows, plan, second=True)["verdict"], "promising")
