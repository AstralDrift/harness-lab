"""Synthetic paired observations. No benchmark or model."""
import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import paired_rule as rule


class PairedRule(TestCase):
    def test_gains_outweigh_one_loss_at_higher_cost(self):
        rows = [rule.Pair(str(i), int(i == 0), int(i != 0), 1, 3, 10, 20) for i in range(28)]
        result = rule.decide(rows, rule.Plan())
        self.assertEqual(result["verdict"], "accepted")
        self.assertEqual((result["won"], result["lost"]), (27, 1))
        self.assertTrue(result["warnings"])

    def test_budget_and_noise(self):
        plan = rule.Plan()
        rows = [rule.Pair(str(i), 1, int(i != 0)) for i in range(28)]
        self.assertEqual(rule.decide(rows, plan)["verdict"], "promising")
        self.assertEqual(rule.decide(rows*3, plan)["verdict"], "inconclusive")
        for invalid in (rows[:-1], rows*4):
            with self.assertRaises(ValueError):
                rule.decide(invalid, plan)
        with self.assertRaises(ValueError):
            rule.Plan(alpha=float("nan"))

    def test_gap_and_regression(self):
        rows = [rule.Pair(str(i), 1, 0) for i in range(28)]
        self.assertEqual(rule.decide(rows, rule.Plan())["verdict"], "rejected")
        result = rule.decide([rule.Pair("gap", 1, None)] + rows[1:], rule.Plan())
        self.assertEqual((result["lost"], result["verdict"]), (27, "inconclusive"))

    def test_time_can_break_ties_but_repeats_are_not_tasks(self):
        rows = [rule.Pair(str(i), 1, 1, 1, 1, 10, 5) for i in range(28)]
        self.assertEqual(rule.decide(rows, rule.Plan())["verdict"], "accepted")
        self.assertNotEqual(rule.decide(rows[:1]*28, rule.Plan())["verdict"], "accepted")
