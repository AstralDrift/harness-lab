import json
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import dimensions


def example():
    return dict(name="sample", model="fixture", effort="high", price=[1, 1, 1], verdict="repeat",
                tasks=["x", "y"], pairs=3, won=1, lost=1, gaps=2, solves={"A": 2, "B": 2},
                cost={"A": 12, "B": 8}, reference={"label": "A"}, candidate={"label": "B"},
                cost_ci=[-1, -4, 3], ci_over="pairs", p=1.0)


class Dimensions(TestCase):
    def test_equal_solve_rates_can_hide_turnover(self):
        r = dimensions.summarize(example())
        self.assertEqual(r["reference"]["solve_rate"], r["candidate"]["solve_rate"])
        self.assertEqual((r["retention"], r["candidate"]["cost_per_solve"]), (0.5, 4))
        self.assertEqual((r["infra_trials"], r["cost_delta_ci95"]), (2, [-1, -4, 3]))
        self.assertIsNone(r["all_attempt_success"])
        self.assertIsNone(r["repeat_reliability"])

    def test_no_solves_or_interval(self):
        row = dict(example(), solves={"A": 0, "B": 0}, won=0, lost=0, cost_ci=None, ci_over=None)
        r = dimensions.summarize(row)
        self.assertEqual(r["candidate"]["solve_rate"], 0)
        self.assertIsNone(r["candidate"]["cost_per_solve"])
        self.assertIsNone(r["retention"])
        self.assertIsNone(r["cost_delta_ci95"])

    def test_bad_pair_counts(self):
        for bad in (dict(won=0), dict(pairs=2), dict(lost=-1)):
            with self.assertRaises(ValueError):
                dimensions.summarize(dict(example(), **bad))

    def test_cli_reads_without_rewriting_or_exposing_task_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.jsonl"
            original = json.dumps(dict(example(), tasks=["hidden_fixture"])) + "\n"
            path.write_text(original)
            cmd = [sys.executable, str(ROOT / "scripts/dimensions.py"), "--ledger", str(path)]
            raw = subprocess.check_output(cmd + ["--json"], text=True)
            self.assertEqual(json.loads(raw)[0]["tasks"], 1)
            self.assertNotIn("hidden_fixture", raw)
            self.assertIn("retained 1 of 2", subprocess.check_output(cmd, text=True))
            self.assertEqual(path.read_text(), original)
