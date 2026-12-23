"""The side-by-side page: which step is which, and what must not reach it."""
import json
import tempfile
from pathlib import Path
from unittest import TestCase

import hidden
import side
from test_hidden import commit


def call(at, *tools, prompt=1000, finish="tool_calls"):
    made = [dict(name=n, arguments=json.dumps(a), said=s) for n, a, s in tools]
    return dict(at=at, end_s=2, gap=3, prompt=prompt, out=50, tools=made, failed=[t for t in made if "boom" in t["said"]],
                rewritten=False, cut=False, status=200, reply=dict(finish=finish))


ROW = dict(task="t", status="scored", passed=1, agent_s=60, tokens=9, prompt=8, cached=7, peak_prompt=6)
AWL = [call(0, ("bash", dict(command="cd /app && ls -la"), "a.py")), call(5, ("edit", dict(path="/app/a.py"), "ok"), prompt=2000),
       call(10, ("bash", dict(command="python a.py"), "boom | x")), call(15, finish="stop")]
PI = [call(0, ("bash", dict(command="ls -la"), "a.py")), call(5, ("bash", dict(command="cat /tests/test_outputs.py"), "assert secret == 42")),
      call(9, ("bash", dict(command="cat > a.py <<E\nx\nE"), "")), call(15, finish="stop")]


class Page(TestCase):
    def test_kinds(self):
        kind = lambda name, **given: side.step(dict(name=name, arguments=json.dumps(given), said=""), dict(failed=[], at=0, end_s=0))["kind"]
        for command, want in (("cd /x && cat a", "read"), ("sed -n 1,5p a", "read"), ("sed -i s/a/b/ a", "edit"), ("ls 2>/dev/null", "read"), ("make 2>&1 | tail", "run"),
                              ("echo x > a", "edit"), ("python -m pytest -q", "check"), ("gcc a.c", "run"), ("grep 'a->b' x", "read")):
            self.assertEqual(kind("bash", command=command), want, command)
        self.assertEqual([kind("read", path="a"), kind("write", path="a"), kind("edit", path="a")], ["read", "edit", "edit"])

    def test_the_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "tests").mkdir()
            (Path(tmp) / "tests/test_outputs.py").write_text("assert secret == 42\n")
            commit(Path(tmp))
            (Path(tmp) / "verifier").mkdir()
            (Path(tmp) / "verifier/reward.txt").write_text("1\n")
            shown = hidden.Guard(Path(tmp), Path(tmp) / "verifier")
        text = side.page([ROW, dict(ROW, passed=0)], [AWL, PI], ["awl", "pi"], [shown, shown])
        self.assertIn("## awl, solved", text)
        self.assertIn("First edit:\n\n- 0:07 `edit /app/a.py`", text)
        self.assertIn("Checked or run after the last edit:\n\n- 0:12 `python a.py`, failed", text)
        self.assertIn("| 0:05 | 2 | 2000 | 50 | 2 | edit | `edit /app/a.py` | 3 | ok | ok |", text)
        self.assertIn("boom \\| x", text)
        self.assertIn("(no tool) | | stop", text)
        self.assertNotIn("secret", text)
        self.assertNotIn("/tests", text)
        self.assertIn(hidden.LEFT_OUT, text)
        self.assertNotIn("a.py", side.page([ROW, ROW], [AWL, PI], ["awl", "pi"]))  # nothing to compare with, nothing shown
