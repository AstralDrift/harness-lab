import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from awl_qa import verify_start
from repeat import summarize
from score import read_list


class Repeats(TestCase):
    def test_runtime_drift(self):
        start = dict(awl="start", sandbox="off", mode="auto", model="muse-glimmer-1.5", commit="abcdef0")
        verify_start([start], "abcdef0")
        for records in ([], [start, start], *[[dict(start, **{k: "other"})] for k in start]):
            with self.assertRaises(ValueError):
                verify_start(records, "abcdef0")

    def test_flips_and_gaps(self):
        a = {"x": {"passed": 1}, "y": {"passed": 0}}
        b = {"x": {"passed": 0}, "y": {"passed": 0}}
        _, flips = summarize([a, a, b])
        self.assertAlmostEqual(flips["x"], 2/3)
        self.assertEqual(flips["y"], 0)
        for runs in ([a], [a, {}], [{}, {}]):
            with self.assertRaises(ValueError):
                summarize(runs)

    def test_same_commit_with_another_prompt_is_not_a_repeat(self):
        """p136-t1-b ran AWL_PLAN=on under the control's commit label, 5365 prompt bytes against 4742."""
        a = {"x": {"passed": 1, "system_bytes": 4742}}
        b = {"x": {"passed": 1, "system_bytes": 5365}}
        summarize([a, a])
        with self.assertRaises(ValueError):
            summarize([a, b])

    def test_development_only(self):
        tasks = Path(__file__).resolve().parents[1] / "tasks"
        names = read_list(tasks / "focus4.txt")
        self.assertEqual(len(names), 4)
        self.assertEqual(len(set(names)), 4)
        self.assertLessEqual(set(names), set(read_list(tasks / "wide10.txt")))
