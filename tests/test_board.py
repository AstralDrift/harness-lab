import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from board import select


class PublicResults(TestCase):
    def test_only_three_scored_attempts_per_matched_task(self):
        base = dict(model="Qwen/Qwen4-35B-A3B-FP8", effort="high", task="a",
                    benchmark="terminal-bench-2.1", harness="pi", verdict="pass")
        rows = [dict(base, attempt=str(i)) for i in (1, 2, 3)]
        rows[0]["verdict"] = "fail"
        rows += [dict(rows[0], **change) for change in [
            dict(effort="low"), dict(task="z"), dict(benchmark="deep-swe"),
            dict(attempt="", verdict="infra-excluded")]]
        self.assertAlmostEqual(select(rows, ["a"])["Qwen4 high"]["pi"], 2/3)
        self.assertFalse(select(rows, ["a", "b"]))
        self.assertFalse(select(rows[1:], ["a"]))
        with self.assertRaises(ValueError):
            select(rows + rows[:1], ["a"])
