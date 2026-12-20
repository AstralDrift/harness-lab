from pathlib import Path
from unittest import TestCase

TASKS = Path(__file__).resolve().parents[1] / "tasks"


def names(stage):
    return [line for line in (TASKS / (stage + ".txt")).read_text().splitlines()
            if line and not line.startswith("#")]


class WideTest(TestCase):
    def test_fresh_comparison(self):
        tasks = names("wide20")
        self.assertEqual(len(tasks), 20)
        self.assertEqual(len(set(tasks)), 20)
        self.assertLessEqual(set(tasks), set(names("terminal-bench-2.1")))
        for stage in ("wide10", "smoke", "vision-check", "exclude-from-board-cell"):
            self.assertFalse(set(tasks).intersection(names(stage)), stage)
