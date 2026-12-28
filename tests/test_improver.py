import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import climb
import improver


class Roles(TestCase):
    def test_consent_and_blind_handoff(self):
        self.assertEqual(improver.roles([], False), {})
        with self.assertRaises(ValueError):
            improver.roles(["cause"], False)
        with tempfile.TemporaryDirectory() as tmp:
            c = SimpleNamespace(cand=Path(tmp), conf=dict(cloud=["cause"], private="secret"))
            with self.assertRaises(climb.Waiting), mock.patch.object(climb.awl_draft, "ask", side_effect=AssertionError):
                improver.exchange(c, "cause", "one", {"question": "why"}, lambda: self.fail())
            folder = c.cand / "roles/one"
            self.assertNotIn("secret", (folder / "input.json").read_text())
            (folder / "output.json").write_text(json.dumps({"cause": "guess"}))
            self.assertEqual(improver.exchange(c, "cause", "one", {"question": "why"}, None), {"cause": "guess"})
            with self.assertRaises(ValueError):
                improver.exchange(c, "cause", "one", {"question": "changed"}, None)

    def test_regression_keeps_previous_worker(self):
        old, new = dict(sha256="old"), dict(sha256="new")
        c = SimpleNamespace(s=dict(ref=old, accepted=[]))
        self.assertFalse(improver.retain(c, new, ["fixed", "lint"], ["check", "lint"]))
        self.assertEqual(c.s["ref"], old)
        self.assertTrue(improver.retain(c, new, ["fixed", "lint"], ["fixed", "fixed"]))
        self.assertEqual(c.s["ref"], new)
        self.assertEqual(c.s["previous_ref"], old)
