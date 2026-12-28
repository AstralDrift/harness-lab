"""The examples in loop.md are accepted by the scripts they are for."""
import json
import re
import subprocess
import sys
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import decisions
import misses

PAGE = (ROOT / "loop.md").read_text() if (ROOT / "loop.md").exists() else ""


class StartPage(TestCase):
    def test_miss_record(self):
        note, analysis = (json.loads(x) for x in re.findall(r"echo '(\{.*\})' >", PAGE))
        self.assertEqual(set(misses.view(dict(task="made-up", **note, **analysis))), set(misses.FIELDS))

    def test_ladder_file(self):
        spec = json.loads(re.search(r"```json\n(.*?)```", PAGE, re.S)[1])
        self.assertEqual(set(spec), {"misses", "solved", "min_fixed", "min_wins", "cases"})
        for case in spec["cases"]:
            self.assertEqual(set(case), {"task", "split", "project", "question", "answer", "was_right"})
            decisions.question(case["question"], case["task"])

    def test_commands_exist(self):
        lines = re.findall(r"^python3 scripts/climb\.py (\w+) (.*)$", PAGE, re.M)
        self.assertEqual([x[0] for x in lines], ["init", "loop", "loop"])
        for command, rest in lines:
            known = subprocess.run([sys.executable, str(ROOT / "scripts/climb.py"), command, "--help"], capture_output=True, text=True).stdout
            for flag in re.findall(r"(?<!\S)--[a-z-]+", rest.partition("#")[0]):
                self.assertIn(flag, known)
