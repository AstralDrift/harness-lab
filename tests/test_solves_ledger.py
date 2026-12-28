import sys
import tempfile
from pathlib import Path
from unittest import TestCase, mock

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
        killed = dict(t, job="none", status="infra", spoiled=True, reason="Harbor ended without a trial result")
        self.assertTrue(ab.cut_short(killed, Path("nowhere")))  # Harbor died with the lab: that is no try either
        self.assertTrue(ab.again(t, dict(gap, first=dict(stopped=True))))

    def test_only_the_ladder_gives_a_killed_try_back(self):
        """Without it the registered number of tries is a limit, whatever ended them."""
        for guard in (None, lambda job, row: False):
            with tempfile.TemporaryDirectory() as tmp:
                lab = Path(tmp)
                (lab / "jobs/job").mkdir(parents=True)  # Harbor began and left no result
                t = dict(job="job", pair=0, task="t", retry_limit=1)
                ab.save(lab / "state", {"job": t})
                with (mock.patch.object(ab, "claim"), mock.patch.object(ab, "other_harbor", return_value=True), mock.patch.object(ab, "halt"),
                      mock.patch.object(ab, "check", return_value=["enough"])):
                    (lab / "arena/harbor").mkdir(parents=True)
                    (lab / "arena/harbor/awl_agent.py").write_text("")
                    with self.assertRaisesRegex(ab.Refused, "enough"):
                        ab.run({}, [t], lab / "state", lab, lab, guard=guard)
                self.assertEqual(ab.read_state(lab / "state")["job"].get("stopped", False), bool(guard))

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

    def test_drift_between_stages_and_looks(self):
        import tempfile
        data = rows(*[(str(i), 0, 1, 10, 10) for i in range(8)])
        policy = ab.policy(dict(batch=8))
        first = ledger.entry("a", "h", data, "old", 16, "m", "e", PRICE, policy=policy)
        self.assertEqual(first["verdict"], "confirm")
        changed = [dict(r, task="other"+r["task"], serving_id="c"*64) for r in data]
        second = ledger.entry("b", "h", changed, "old", 16, "m", "e", PRICE, first=first, policy=policy)
        self.assertEqual(second["verdict"], "inconclusive")
        exp = dict(name="start", model="m", effort="e", tasks=list("01234567"), policy=policy,
                   arms=[dict(label=a, sha256=a*2, env={}) for a in ("old", "new")])
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            tied = [dict(r, passed=0) for r in data]
            prior = ledger.accumulate(folder, [], exp, tied, "h", PRICE, None)
            for key in ("serving_id", "adapter_sha256", "verified"):
                more = [dict(r, job="later"+r["job"], **{key:"d"*64}) for r in data]
                line = ledger.accumulate(folder, [prior], dict(exp, name=key, previous="start"), more, "h", PRICE, None)
                self.assertEqual((line["verdict"], line["gaps"]), ("inconclusive", 8))
