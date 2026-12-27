import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ab
import ledger
from test_ledger import rows, PRICE


class SolvesLedger(TestCase):
    def test_more_solves_at_triple_cost(self):
        data = rows(*[(str(i), int(i == 0), int(i != 0), 10, 30) for i in range(28)])
        result = ledger.entry("a", "h", data, "old", 56, "m", "e", PRICE, policy=ab.policy({}))
        self.assertEqual((result["rule"], result["verdict"]), ("solves-v2", "confirm"))
