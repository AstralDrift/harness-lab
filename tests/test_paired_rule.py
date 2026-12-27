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
