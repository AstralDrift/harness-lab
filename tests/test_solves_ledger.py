import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ab
import ledger
from test_ledger import rows as raw_rows, PRICE


def rows(*pairs):
    return [dict(r, verified=True, serving_id="a"*64, adapter_sha256="b"*64) for r in raw_rows(*pairs)]


class SolvesLedger(TestCase):
    def test_more_solves_at_triple_cost(self):
        data = rows(*[(str(i), int(i == 0), int(i != 0), 10, 30) for i in range(28)])
        result = ledger.entry("a", "h", data, "old", 56, "m", "e", PRICE, policy=ab.policy({}))
        self.assertEqual((result["rule"], result["verdict"]), ("solves-v2", "confirm"))

    def test_look_chain(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            data = rows(*[(str(i), 1, 1, 10, 10) for i in range(8)])
            exp = dict(name="start", model="m", effort="e", tasks=list("01234567"), policy=ab.policy(dict(batch=8, looks=2)),
                       arms=[dict(label=a, sha256=a*2, env={}) for a in ("old", "new")])
            first = ledger.accumulate(directory, [], exp, data, "h", PRICE, None)
            self.assertEqual(first["verdict"], "promising")
            exp.update(name="again", previous="start")
            with self.assertRaises(ab.Refused):
                ledger.accumulate(directory, [first], exp, data, "h", PRICE, None)
            more = [dict(r, job="next"+r["job"]) for r in data]
            second = ledger.accumulate(directory, [first], exp, more, "h", PRICE, None)
            self.assertEqual((second["pairs"], second["verdict"]), (16, "inconclusive"))
            (directory / "start.pairs").write_text("[]")
            with self.assertRaises(ab.Refused):
                ledger.accumulate(directory, [first], exp, more, "h", PRICE, None)

    def test_retry_cap(self):
        t = dict(retry_limit=1)
        gap = dict(status="infra", spoiled=True)
        self.assertTrue(ab.again(t, gap))
        self.assertFalse(ab.again(t, dict(gap, first={})))
        self.assertFalse(ab.again(t, dict(gap, status="scored", passed=0)))

    def test_legacy_display(self):
        old = ledger.read(ledger.FILE)
        before = repr(old)
        self.assertIn("[cost-v1]", ledger.show(old))
        self.assertEqual(before, repr(old))

    def test_mixed_serving_ids_cannot_confirm(self):
        data = rows(*[(str(i), 0, 1, 10, 10) for i in range(7)])
        for i, row in enumerate(data):
            row.update(serving_id=("a" if i%2 else "b")*64)
        result = ledger.entry("mixed", "h", data, "old", 14, "m", "e", PRICE, policy=ab.policy(dict(batch=7)))
        self.assertEqual((result["verdict"], result["gaps"], result["lost"]), ("inconclusive", 7, 0))
