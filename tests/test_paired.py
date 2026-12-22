import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from paired import cpu_warning, result, split
from score import Job


class Pairs(TestCase):
    def test_unfinished_and_ambiguous(self):
        j = Job("test")
        self.assertEqual(result(j, "a"), "-")
        j.attempts["a"].append((0, "v1"))
        self.assertEqual(result(j, "a"), "miss")
        j.unscored["a"].append("setup failure")
        self.assertEqual(result(j, "a"), "gap")
        j.attempts["b"].extend([(1, "v1"), (1, "v1")])
        self.assertEqual(result(j, "b"), "gap")

    def test_only_complete_pairs_count(self):
        rows = {t: {"awl": a, "pi": b} for t, a, b in [
            ("a", "pass", "miss"), ("b", "miss", "pass"),
            ("c", "pass", "pass"), ("d", "miss", "miss"),
            ("e", "-", "miss"), ("f", "pass", "gap")]}
        self.assertEqual(split(rows, "pi"), {
            "win": ["a"], "loss": ["b"], "both pass": ["c"], "both miss": ["d"]})

    def test_mixed_cpu_policies_are_flagged(self):
        a, b = Job("a"), Job("b")
        a.cpu, b.cpu = {"auto"}, {"ignore"}
        self.assertIn("CPU policy differs", cpu_warning([a, b]))
        b.cpu = {"auto"}
        self.assertEqual(cpu_warning([a, b]), "")
