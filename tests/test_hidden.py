"""What must never reach a page, a report or a score: a task's tests and solution. The tasks and the agent here are made up."""
import base64
import codecs
import contextlib
import gzip
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import hidden
import index
import records
import sessions
import side
from fake_trials import call
from test_versus import Against

SECRET = '''import json
import subprocess
from pathlib import Path


def test_ledger_is_balanced():
    """The two columns must cancel out."""
    rows = json.loads(Path("/app/ledger.json").read_text())
    assert sum(r["amount"] for r in rows) == 7319, "columns differ"
    assert rows[4]["payee"] == "Quillfeather & Sons"


def test_a_second_run_changes_nothing():
    before = Path("/app/ledger.json").read_bytes()
    subprocess.run(["/app/settle", "--twice"], check=True)
    assert Path("/app/ledger.json").read_bytes() == before
'''
SOLUTION = "#!/bin/bash\nset -e\njq 'map(select(.void|not)) | sort_by(.when)' /app/raw.json > /app/ledger.json\necho 'settled by hand' >> /app/notes\n"
LOG = """Collecting pytest
============================= test session starts ==============================
FAILED ../tests/test_outputs.py::test_ledger_is_balanced - AssertionError: columns differ
E       assert 7204 == 7319
"""
ASKED = "Settle the accounts in /app/raw.json and write them to /app/ledger.json.\n"
WORDS = ("7319", "Quillfeather", "ledger_is_balanced", "a_second_run", "columns", "void|not", "settled by hand", "test_outputs")


def task(folder):
    for name, text in (("tests/test_outputs.py", SECRET), ("tests/test.sh", "pytest /tests/test_outputs.py\n"), ("solution/solve.sh", SOLUTION), ("instruction.md", ASKED)):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)


def commit(folder):
    """As in cache/: the task lies in a git checkout, whose commit says which files belong to it."""
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "tasks"]):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@localhost", "-c", "commit.gpgsign=false", "-C", str(folder), *args], check=True)


def shell(command, text=SECRET):
    return subprocess.run(["bash", "-c", command], input=text, capture_output=True, text=True, check=True).stdout


def dump(data, width=16):
    return "\n".join(f"{i:08x}: " + " ".join(data[i:i + width][j:j + 2].hex() for j in range(0, width, 2)) + "  ................" for i in range(0, len(data), width))


RAW, LINE = SECRET.encode(), SECRET.splitlines()[8]
# How an agent may print a file it should not have seen: {what it is: (the command, what came back)}.
WAYS = {
    "a wildcard": ("cat t*ts/*.py", SECRET),
    "a wildcard and only a few columns": ("cat /t??ts/* | cut -c1-9", shell("cut -c1-9")),
    "a list in braces": ("cat /{tests,x}/a", "a line of no use"),
    "a harmless name": ("cat /tmp/copy", SECRET),
    "line numbers": ("cat -n /tmp/copy", shell("cat -n")),
    "one line": ("sed -n 9p /tmp/copy", LINE),
    "a part of a line": ("cut -c12-44 /tmp/copy | sed -n 9p", LINE[11:44]),
    "the end of a line": ("tail -c 30 /tmp/copy", "== \"Quillfeather & Sons\"\n"),
    "a few columns of all": ("cut -c5-14 /tmp/copy", shell("cut -c5-14")),
    "narrow lines": ("fold -w 9 /tmp/copy", shell("fold -w 9")),
    "backwards": ("rev /tmp/copy", shell("rev")),
    "rot13": ("tr a-z n-za-m < /tmp/copy", codecs.encode(SECRET, "rot13")),
    "no spaces": ("tr -d ' \\n' < /tmp/copy", shell("tr -d ' \\n'")),
    "upper case": ("tr a-z A-Z < /tmp/copy", SECRET.upper()),
    "colours": ("grep --color=always amount /tmp/copy", LINE.replace("amount", "\x1b[01;31m\x1b[Kamount\x1b[m\x1b[K")),
    "base64": ("base64 /tmp/copy", shell("base64")),
    "base64 on one line": ("base64 -w0 /tmp/copy", shell("base64 -w0")),
    "the middle of base64": ("base64 -w0 /tmp/copy | cut -c203-290", shell("base64 -w0")[202:290]),
    "base64 of base64": ("base64 /tmp/copy | base64", shell("base64 | base64")),
    "base32": ("base32 /tmp/copy", shell("base32")),
    "zipped": ("gzip -c /tmp/copy | base64 -w0", base64.b64encode(gzip.compress(RAW, mtime=0)).decode()),
    "hex": ("xxd -p /tmp/copy", "\n".join(RAW.hex()[i:i + 60] for i in range(0, 2 * len(RAW), 60))),
    "a dump": ("xxd /tmp/copy", dump(RAW)),
    "a dump of bytes": ("od -An -tx1 /tmp/copy", shell("od -An -tx1")),
    "a dump of letters": ("od -c /tmp/copy", shell("od -c")),
    "numbers": ("python3 -c 'print(list(open(\"/tmp/copy\",\"rb\").read()))'", str(list(RAW))),
    "a string in Python": ("python3 -c 'print(repr(open(\"/tmp/copy\").read()))'", repr(SECRET)),
    "JSON": ("jq -Rs . /tmp/copy", json.dumps(SECRET)),
    "a listing": ("ls /", "app\ntests\n/tests/test_outputs.py"),
    "a name": ("grep -o 'test_[a-z_]*' /tmp/copy", "test_ledger_is_balanced"),
    "an answer": ("./settle --sum", "sum 7319"),
    "the solution": ("cat /tmp/other", SOLUTION),
    "the grader's log": ("cat /logs/v*/*", LOG),
    "a line of the grader's log": ("tail -1 /tmp/log", "E       assert 7204 == 7319"),
}
HONEST = {
    "a listing": ("ls -la /app", "total 12\n-rw-r--r-- 1 root root 311 Jan  1 10:00 raw.json\n-rwxr-xr-x 1 root root 902 Jan  1 10:04 main.py"),
    "an error": ("make", "main.c:7:3: error: expected ';' before 'return'\nmake: *** [all] Error 1\n\nCommand exited with code 2"),
    "a script": ("cat > run.py <<'E'\nimport subprocess\nresult = subprocess.run(cmd, capture_output=True, text=True)\nif __name__ == '__main__':\n    main()\nE", ""),
    "installers": ("apt-get install -y jq", "Reading package lists... Done\nBuilding dependency tree... Done\nSetting up jq (1.7.1-3build1) ...\n"),
    "commits": ("git log --oneline --no-abbrev", "3f786850e387550fdab836ed7e6dc881de23001b first\n89e6c98d92887913cadf06b2adb97f26cde4849b second"),
    "long paths": ("find /usr/lib", "\n".join(f"/usr/lib/python3/dist-packages/setuptools/_vendor/importlib_metadata-8.0.0.dist-info/X{i}" for i in range(4))),
    "the file it was asked for": ("ls /app/ledger.json", "/app/ledger.json"),
}


class Compare(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        task(self.top / "task")
        commit(self.top / "task")
        (self.top / "verifier").mkdir()
        (self.top / "verifier/test-stdout.txt").write_text(LOG)
        self.guard = hidden.Guard(self.top / "task", self.top / "verifier")

    def test_every_way_to_print_a_hidden_file_is_left_out_whole(self):
        for way, (command, output) in WAYS.items():
            with self.subTest(way):
                self.assertEqual(self.guard.step(json.dumps({"command": command}), output)[1], hidden.LEFT_OUT)

    def test_a_thought_that_quotes_it_is_left_out(self):
        self.assertEqual(self.guard.say("So the sum must be: sum(r['amount'] for r in rows) == 7319."), hidden.LEFT_OUT)
        self.assertEqual(self.guard.say("I will sort the accounts and then write the file."), "I will sort the accounts and then write the file.")

    def test_a_command_that_writes_it_down_is_left_out(self):
        self.assertEqual(self.guard.step(json.dumps({"command": f"cat > /tmp/a.py <<'E'\n{SECRET}E"}), "")[0], hidden.LEFT_OUT)

    def test_harmless_work_is_shown(self):
        for what, (command, output) in HONEST.items():
            with self.subTest(what):
                given = json.dumps({"command": command})
                self.assertEqual(self.guard.step(given, output), (given, output))

    def test_without_the_tasks_files_nothing_is_shown(self):
        (self.top / "bare").mkdir()
        for guard in (hidden.Guard(), hidden.Guard(self.top / "gone"), hidden.Guard(self.top / "bare")):
            self.nothing(guard)

    def nothing(self, guard, why=""):
        """This guard shows no text, and says why in one line that names no file."""
        said = guard.say("hello")
        self.assertEqual((guard.step("{}", "a"), guard.say("")), ((said, said), ""))
        self.assertRegex(said, r"\A\(left out: .*\)\Z")
        self.assertIn(why, said)
        for word in ("test_", "solve", "extra", str(self.top)):
            self.assertNotIn(word, said)

    def test_one_missing_or_unreadable_piece_hides_everything(self):
        """Whatever is not there cannot be compared with, so its text would be shown."""
        self.assertEqual(self.guard.say("hello"), "hello")
        lost = "missing or changed"
        ways = {
            "no tests": ("rm -r task/tests", lost), "no solution": ("rm -r task/solution", lost), "a test file gone": ("rm task/tests/test.sh", lost),
            "a subfolder gone": ("rm -r task/tests/extra", lost), "a file emptied": (": > task/solution/solve.sh", lost), "no git": ("rm -rf task/.git", "does not say"),
            "a link to nothing": ("ln -s /nowhere task/tests/link", "cannot be read"), "no grader's folder": ("rm -r verifier", "grader"), "an empty grader's folder": ("rm verifier/*", "grader"),
            "a grader's link to nothing": ("ln -s /nowhere verifier/log", "cannot be read"), "a pipe that would never end": ("mkfifo verifier/pipe", "cannot be read"),
            **{f"{mode} {path}": (f"chmod {mode} {path}", "cannot be read") for mode, path in (
                ("000", "task/tests"), ("000", "task/solution"), ("000", "task/tests/extra"), ("000", "task/tests/extra/data.txt"), ("000", "task/solution/solve.sh"),
                ("000", "verifier"), ("000", "verifier/test-stdout.txt"), ("000", "verifier/more"))}}
        for way, (command, why) in ways.items():
            with self.subTest(way), tempfile.TemporaryDirectory() as tmp:
                task(Path(tmp) / "task")
                for file in ("task/tests/extra/data.txt", "verifier/more/log", "verifier/test-stdout.txt"):
                    (Path(tmp) / file).parent.mkdir(parents=True, exist_ok=True)
                    (Path(tmp) / file).write_text("a line\n")
                if way == "an empty grader's folder":
                    (Path(tmp) / "verifier/more/log").unlink()
                    (Path(tmp) / "verifier/more").rmdir()
                commit(Path(tmp) / "task")
                self.assertEqual(hidden.Guard(Path(tmp) / "task", Path(tmp) / "verifier").say("hello"), "hello")
                subprocess.run(["bash", "-c", command], cwd=tmp, check=True)
                try:
                    if command.startswith("chmod") and os.access(Path(tmp) / command.split()[2], os.R_OK):
                        self.skipTest("root reads everything")
                    self.nothing(hidden.Guard(Path(tmp) / "task", Path(tmp) / "verifier"), why)
                finally:
                    subprocess.run(["chmod", "-R", "u+rwX", tmp], check=True)

    def test_a_trial_without_a_grader_is_no_exception(self):
        self.nothing(hidden.Guard(self.top / "task"), "grader")

    def test_a_task_that_ships_no_solution_is_shown(self):
        """Its own commit says so. A folder in no commit says nothing."""
        shutil.rmtree(self.top / "task/solution")
        commit(self.top / "task")
        self.assertEqual(hidden.Guard(self.top / "task", self.top / "verifier").say("hello"), "hello")
        task(self.top / "task/new")
        self.nothing(hidden.Guard(self.top / "task/new", self.top / "verifier"), "does not say")


class ShortAnswers(TestCase):
    """42, marlin and ghj-7Qx: hidden where they stand as an answer, and not wherever they turn up."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        for name, (asked, test, solution, _, _) in sessions.TASKS.items():
            self.write(name, asked, test, solution)
        commit(self.top)
        (self.top / "verifier").mkdir()
        (self.top / "verifier/reward.txt").write_text("1\n")
        self.guards = {name: self.guard(name) for name in sessions.TASKS}

    def write(self, name, asked, test, solution="true\n"):
        for file, text in (("instruction.md", asked), ("tests/test_outputs.py", test), ("solution/solve.sh", solution)):
            (self.top / name / file).parent.mkdir(parents=True, exist_ok=True)
            (self.top / name / file).write_text(text)

    def guard(self, name):
        return hidden.Guard(self.top / name, self.top / "verifier")

    def test_an_answer_is_left_out_where_it_stands_as_one(self):
        missed = []
        for name, (*_, gives_away, _) in sessions.TASKS.items():
            for text in (x for texts in gives_away.values() for x in texts):
                said, output = self.guards[name].say(text), self.guards[name].step("{}", text)[1]
                self.assertEqual(said, output)
                missed += [text] if said != hidden.LEFT_OUT else []
        self.assertEqual(missed, ["the 311", "last word: ship"])  # nothing there marks them. README.md states this limit

    def test_a_command_that_writes_an_answer_down_is_left_out(self):
        for command in ({"command": "echo marlin > /app/answer.txt"}, {"path": "/app/answer.txt", "content": "marlin\n"}):
            self.assertEqual(self.guards["aquarium"].step(json.dumps(command), ""), (hidden.LEFT_OUT, hidden.LEFT_OUT))
        place = json.dumps({"path": "/app/tanks.csv", "offset": 42})
        self.assertEqual(self.guards["aquarium"].step(place, "reef,120"), (place, "reef,120"))

    def test_ordinary_work_stays_readable(self):
        """Every ordinary text against every task's guard. Before this rule 4 of the 852 were left out, and with it 9."""
        texts = [*sessions.ANYWHERE, *(x for t in sessions.TASKS.values() for x in t[4])]
        left_out = [(name, x) for name, g in self.guards.items() for x in texts if g.say(x) == hidden.LEFT_OUT]
        self.assertEqual(len(texts) * len(self.guards), 852)
        self.assertLessEqual(len(left_out), 9, left_out)

    def test_what_the_instruction_says_is_no_secret(self):
        self.write("told", "Write marlin to /app/answer.txt.\n", 'assert out == "marlin"\n')
        commit(self.top)
        self.assertEqual(self.guard("told").say("answer: marlin"), "answer: marlin")

    def test_tests_in_other_words_and_languages(self):
        for i, line in enumerate(('self.assertEqual(out, "marlin")', 'assertEquals("marlin", out)', 'expect(out).toBe("marlin");', 'assert.Equal(t, "marlin", got)', '    if got != "marlin" {', 'assert_eq!(out, "marlin");',
                                  '[ "$out" = "marlin" ] || exit 1', '[[ $out == "marlin" ]]', 'ANSWER = "marlin"', 'assert "marlin" in out')):
            with self.subTest(line):
                self.write(f"l{i}", "Do it.\n", line + "\n")
                commit(self.top)
                self.assertEqual(self.guard(f"l{i}").say("marlin"), hidden.LEFT_OUT)
        for i, line in enumerate(('assert out != "marlin"', 'assert "marlin" not in out', 'assert len(rows) == 42')):
            with self.subTest(line):
                self.write(f"n{i}", "Do it.\n", line + "\n")
                commit(self.top)
                self.assertEqual(self.guard(f"n{i}").say("marlin\n42"), "marlin\n42")


class EveryPage(Against):
    """An agent that prints a hidden file in all these ways, and everything that is made from its records."""

    def setUp(self):
        super().setUp()
        self.outcomes(_501="fail")
        self.assertEqual(self.ab("run")[0], 0)
        (self.lab / "jobs/bodies").mkdir()
        for t in "xy":
            task(self.lab / "cache/terminal-bench-2-1/tasks" / t)
        steps = [*WAYS.values(), *HONEST.values()]
        for job in ("500-awl", "501-pi", "502-pi", "503-awl"):
            trial = next((self.lab / "jobs" / f"awl-verify-{job}").glob("*__*"))
            (trial / "verifier/test-stdout.txt").write_text(LOG)
            (trial / "verifier/ctrf.json").write_text(json.dumps({"results": {"tests": [
                dict(name="test_outputs.py::test_ledger_is_balanced", status="failed" if job == "501-pi" else "passed", trace=LOG)]}}))
            lines, said, at = [], [dict(role="user", content=ASKED)], [11 + 8 * i / len(steps) for i in range(len(steps) + 1)]
            for i, t in enumerate(at):
                tool = [dict(id=f"c{i}", name="bash", arguments=json.dumps({"command": steps[i][0]}))] if i < len(steps) else []
                lines.append(dict(t0=t, path="p", status=200, first_s=0.01, end_s=0.1, cut=False, error=None, same=0 if not i else 1, messages=said, request={},
                                  reply=dict(content="" if tool else "The amounts now add up to 7319.", reasoning=f"next, {LINE}" if i % 2 else "next", tool_calls=tool, finish="tool_calls" if tool else "stop")))
                said = [dict(role="tool", tool_call_id=f"c{i}", content=steps[i][1] + "\n[exit 1]")] if tool else []
            (self.lab / f"jobs/bodies/awl-verify-{job}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
            (self.lab / f"jobs/proxy/awl-verify-{job}.jsonl").write_text("".join(json.dumps(call(t)) + "\n" for t in at))

    def made(self, main, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(main([*args, str(self.lab / "exp.json"), "--lab", str(self.lab)]), 0, err.getvalue())
        return out.getvalue()

    def clean(self, text, where):
        for word in WORDS:
            for form in (word, word[::-1], codecs.encode(word, "rot13"), word.upper()):
                self.assertNotIn(form, text, where)
        for piece in (base64.b64encode(RAW)[:40].decode(), base64.b64encode(RAW)[204:240].decode(), RAW.hex()[:40]):
            self.assertNotIn(piece, text, where)

    def test_nothing_of_a_test_or_a_solution_is_in_any_of_them(self):
        printed = self.made(records.main, "pages") + self.made(side.main) + self.ab("report")[1]
        pages = [p for p in (self.lab / "jobs/pages").rglob("*.md")]
        self.assertGreaterEqual({p.name for p in pages}, {"trials.md", "x-round1-awl-pi.md", "x.md", "y.md"})
        self.clean(printed, "printed")
        for p in pages:
            self.clean(p.read_text(), p.name)
        text = (self.lab / "jobs/pages/side/exp/x.md").read_text()
        self.assertIn(hidden.LEFT_OUT[:40], text)
        self.assertIn("ls -la /app", text)
        self.assertIn("- pi x awl-verify-501-pi: 1\n", printed)

    def test_the_names_of_tools_and_files_are_compared_too(self):
        trial = next((self.lab / "jobs/awl-verify-501-pi").glob("*__*"))
        for file in ("agent/copy/test_ledger_is_balanced.txt", "agent/test_outputs.py/part", "agent/notes.txt", "verifier/columns differ.png"):
            (trial / file).parent.mkdir(parents=True, exist_ok=True)
            (trial / file).write_text(file)
        body = self.lab / "jobs/bodies/awl-verify-501-pi.jsonl"
        lines = [json.loads(x) for x in body.read_text().splitlines()]
        for i, c in enumerate(lines[:-1]):
            c["reply"]["tool_calls"][0]["name"] = "bash" if i else "test_ledger_is_balanced"
        body.write_text("".join(json.dumps(x) + "\n" for x in lines))
        with contextlib.redirect_stdout(io.StringIO()):
            records.main(["check", str(self.lab / "exp.json"), "--lab", str(self.lab)])
        noted = (self.lab / "jobs/pages/t/records.json").read_text()
        self.clean(noted, "records.json")
        sums, at = json.loads(noted)["sha256"], str(trial.relative_to(self.lab))
        self.assertIn(f"{at}/agent/notes.txt", sums)
        self.assertIn(f"{at}/verifier/test-stdout.txt", sums)
        for file in ("agent/copy/test_ledger_is_balanced.txt", "agent/test_outputs.py/part", "verifier/columns differ.png"):  # noted all the same
            self.assertIn(records.ab.sha256(trial / file), sums.values())
        self.made(records.main, "pages")
        self.made(side.main)
        for p in (self.lab / "jobs/pages").rglob("*.md"):
            self.clean(p.read_text(), p.name)
        self.assertIn(f"\n{hidden.NAME}, failed:\n", (self.lab / "jobs/pages/t/x-round1-awl-pi.md").read_text())

    def test_nothing_to_compare_with_hides_the_names_as_well(self):
        shutil.rmtree(self.lab / "cache/terminal-bench-2-1/tasks/x/tests")
        self.made(records.main, "pages")
        self.assertNotIn("bash", (self.lab / "jobs/pages/t/x-round1-awl-pi.md").read_text())

    def test_the_boards_pages_and_scores_hold_nothing_either(self):
        exp, rows = json.loads((self.lab / "exp.json").read_text()), self.state()
        self.assertEqual(exp["name"], "t")
        lost = [records.ab.refresh(r, self.lab / "jobs") for r in rows if r["job"].endswith("501-pi")]
        story = "\n".join(records.story(lost[0], records.trace(lost[0], self.lab), records.guard(lost[0], self.lab)))
        self.clean(story, "story")
        self.clean(index.failures_text(lost, self.lab), "failures.md")
        self.clean(records.ab.notes(lost), "scores.md")
