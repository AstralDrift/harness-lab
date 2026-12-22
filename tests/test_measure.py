import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from measure import after_timeout, unrecovered
from unittest import TestCase


class TestLate(TestCase):
    def test_late(self):
        d = {
            "exception_info": {"exception_type": "AgentTimeoutError"},
            "agent_execution": {"finished_at": "1970-01-01T00:00:10Z"},
            "finished_at": "1970-01-01T00:00:16Z",
        }
        rows = [dict(t0=x) for x in [9, 10, 11.01, 13, 15, 18]]
        events = [
            dict(awl="request", t=f"1970-01-01T00:00:{x}Z") for x in [10, 11, 15, 18]
        ]
        self.assertEqual(after_timeout(d, rows, events), [rows[2], rows[4]])
        self.assertFalse(after_timeout(d, rows, []))
        self.assertEqual(
            after_timeout(d, [dict(t0=11.01), dict(t0=11.03)], events), [dict(t0=11.01)]
        )
        d["exception_info"] = None
        self.assertFalse(after_timeout(d, rows, events))

    def test_only_an_unrecovered_failure_stops_measurement(self):
        """wide20 raman-fitting: one HTTP 500 for an image, answered 200 on the next call."""
        ok, bad = dict(status=200), dict(status=500)
        self.assertFalse(unrecovered([ok, bad, ok]))
        self.assertTrue(unrecovered([ok, bad]))
        self.assertTrue(unrecovered([bad, bad]))
        self.assertFalse(unrecovered([ok, ok]))
