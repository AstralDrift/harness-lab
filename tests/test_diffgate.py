"""What the gate refuses in a change to awl, rule by rule and at its limits."""
import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import diffgate

SRC = '''const base_prompt =
    \\\\one two three four five six seven eight nine ten
    \\\\eleven twelve thirteen fourteen fifteen sixteen
;
const limit = 4;
const hint = "a hint of some length";
test "one line" { try expect(true); }
test "limit" {
    try expect(limit == 4);
    try expect(has("a hint of some length"));
}
const after = 1;
'''
A = "src/a.zig"


def gate(new, old=SRC, path=A, **kw):
    return diffgate.problems({path: (old, new)}, **kw)


class Gate(TestCase):
    def refused(self, got, *parts):
        """Exactly these reasons, in this order."""
        self.assertEqual(len(got), len(parts), got)
        for text, part in zip(got, parts):
            self.assertIn(part, text)

    def test_a_small_change_passes(self):
        self.assertEqual(gate(SRC.replace("limit = 4;", "limit = 5;")), [])
        self.refused(diffgate.problems({}), "no change was made")

    def test_where_a_change_may_be(self):
        ok = {A: (SRC, SRC + "const x = 1;\n")}
        for path in ("docs/a.md", "tests/new.sh", "README.md", "CHANGELOG.md", "src/new.zig"):
            self.assertEqual(diffgate.problems({**ok, path: (None, "text\n")}), [], path)
        for path in ("build.zig", "src/a/b.zig", "src/a.zig.sh", "docs/a.txt", "arena/README.md", "README.md.sh", "x/src/a.zig"):
            self.refused(diffgate.problems({**ok, path: (None, "text\n")}), "off limits")
        for path in ("src/sandbox.zig", "docs/safety.md"):
            self.refused(diffgate.problems({**ok, path: ("x\n", "y\n")}), "needs a person")
        self.refused(diffgate.problems({**ok, "docs/a.md": ("x\n", None)}), "docs/a.md was deleted")
        self.refused(diffgate.problems({"docs/a.md": ("x\n", "y\n")}), "nothing in src/ changed")

    def test_names_of_tasks_benchmarks_and_models(self):
        known = dict(tasks=["fix-git", "fix-git-more"], paths=["/app/x.db"], model="local-one")
        for text, reason in (("fix-git", "names a task: fix-git"), ("a FIX_GIT_b", "names a task: fix_git"), ("fixgitmore", "names a task: fixgitmore"),
                             ("Terminal-Bench", "names a benchmark or its grader: terminal-bench"), ("see /tests here", "names a benchmark"),
                             ("Qwen", "names a model: qwen"), ("/app/x.db", "names a file of a task: /app/x.db"), ("LOCAL-ONE", "names the model of this climb")):
            self.refused(gate(SRC + f"// {text}\n", **known), reason)
            self.assertEqual(gate(SRC + f"// {text}, too\n", SRC + f"// {text}\n", **known), [], text)  # it was there before
        for text in ("prefix-gits", "a/tests", "/app/x.db-wal", "my/app/x.db", "gptx"):
            self.assertEqual(gate(SRC + f"// {text}\n", **known), [], text)
        self.assertEqual(gate(SRC + "// fix-git /app/x.db local-one\n"), [])  # no names given
        ok = {A: (SRC, SRC + "const x = 1;\n")}
        self.refused(diffgate.problems({**ok, "docs/fix-git.md": (None, "x\n")}, **known), "docs/fix-git.md names a task")
        self.assertEqual(diffgate.problems({**ok, "docs/fix-git.md": ("x\n", "y\n")}, **known), [])
        four = gate(SRC + "// qwen llama claude gemini\n")
        self.assertEqual(four, [f"{A} names a model: claude, gemini, llama"])  # sorted, three at most

    def test_safety(self):
        for line in ('getenv("AWL_SANDBOX");', "sandbox.on = false;", "if (any_site) {}", "x.network", "bwrap"):
            self.refused(gate(SRC + line + "\n"), "needs a person")
            self.refused(gate(SRC, SRC + line + "\n"), "needs a person")  # taking it out
        self.assertEqual(gate(SRC + "if (sandbox.on == true) {}\n"), [])
        self.assertEqual(diffgate.problems({A: (SRC, SRC + "const x = 1;\n"), "docs/a.md": ("x\n", "uses bwrap\n")}), [])
        self.refused(gate(SRC + "if (builtin.is_test) return;\n"), "differently under test")
        self.assertEqual(gate(SRC, SRC + "if (builtin.is_test) return;\n"), [])

    def test_unit_tests_stay(self):
        self.refused(gate(SRC.replace('test "limit"', 'test "other"')), 'removed or renamed: test "limit"')
        self.refused(gate(SRC.replace('test "one line" { try expect(true); }\n', "")), 'removed or renamed: test "one line"')
        self.refused(gate(SRC.replace("(limit == 4)", "(limit > 0)")), 'was changed: test "limit"')
        self.refused(gate(SRC.replace("    try expect(limit == 4);\n", "")), 'was changed: test "limit"')
        self.assertEqual(gate(SRC.replace("const after = 1;", "const after = 2;")), [])  # not part of the test above it
        self.assertEqual(gate(SRC + 'test "new" {\n    try expect(true);\n}\n'), [])

    def test_a_test_may_follow_the_text_it_quotes(self):
        new = "a hint of another length"
        old = "a hint of some length"
        self.assertEqual(gate(SRC.replace(old, new)), [])
        self.refused(gate(SRC.replace(f'has("{old}")', f'has("{new}")')), "was changed")  # the source did not change
        self.refused(gate(SRC.replace(old, new).replace("(limit == 4)", "(limit > 0)")), "was changed")
        self.refused(gate(SRC.replace(old, new).replace(f'has("{new}")', f'has("{new}") or true')), "was changed")  # more than the quote
        below = SRC.replace(f'const hint = "{old}";\n', "") + f'const hint = "{old}";\n'
        self.assertEqual(gate(below.replace(old, new), below), [])  # source below a test is source again
        short = SRC.replace(old, "eleven char")  # 11 characters are too few to tell what is quoted
        self.refused(gate(SRC.replace(old, "twelve chars"), short), "was changed")
        exact = SRC.replace(old, "twelve chars")
        self.assertEqual(gate(SRC.replace(old, "other"), exact), [])
        shell = {"tests/e2e.sh": (f"grep '{old}'\nexit 0\n", f"grep '{new}'\nexit 0\n")}
        self.assertEqual(diffgate.problems({A: (SRC, SRC.replace(old, new)), **shell}), [])
        self.refused(diffgate.problems({A: (SRC, SRC + "const x = 1;\n"), **shell}), "tests/e2e.sh: an existing check was changed")
        doc = {"docs/a.md": (f'say "{old}"\n', f'say "{new}"\n')}
        self.refused(diffgate.problems({A: (SRC, SRC + "const x = 1;\n"), **doc, **shell}), "an existing check was changed")  # docs do not justify it

    def test_one_lever(self):
        self.assertEqual(gate(SRC.replace("two", "2")), [])
        far = SRC.replace("two", "2").replace("nine", "9")  # six unchanged words between
        self.refused(gate(far), "more than one lever: 2 separate edits")
        self.assertEqual(gate(SRC.replace("two", "2").replace("eight", "8")), [])  # five
        self.refused(gate(far.replace("sixteen", "16")), "more than one lever: 3 separate edits")
        self.assertEqual(gate(SRC.replace("one two", "1 two")), [])
        code = "const x = 1;\n"
        self.assertEqual(gate(SRC.replace("two", "2") + code * 20), [])
        self.refused(gate(SRC.replace("two", "2") + code * 21), "a system prompt edit together with a code change")
        self.assertEqual(gate(SRC + code * 21), [])
        one, two = 'getenv("AWL_ONE");\n', 'num("AWL_TWO", 1);\n'
        self.assertEqual(gate(SRC + one), [])
        self.assertEqual(gate(SRC + one + two, SRC + one), [])
        self.refused(gate(SRC + one + two), "new settings AWL_ONE, AWL_TWO")
        self.refused(diffgate.problems({A: (SRC, SRC + one), "src/b.zig": (None, two)}), "new settings AWL_ONE, AWL_TWO")

    def test_size(self):
        code = "const x = 1;\n"
        self.assertEqual(gate(SRC + code * 120), [])
        self.refused(gate(SRC + code * 121), "too large: 121 changed lines in src/ (limit 120), 121 in all")
        self.refused(gate(SRC, SRC + code * 121), "too large: 121 changed")  # removed lines count as well
        self.refused(gate(SRC + "const y = 1;\n" * 61, SRC + code * 61), "too large: 122 changed")
        text = lambda n: {A: (SRC, SRC + code), "docs/a.md": (None, "x\n" * n)}
        self.assertEqual(diffgate.problems(text(299)), [])
        self.refused(diffgate.problems(text(300)), "301 in all (limit 300)")
        files = lambda n: {A: (SRC, SRC + code), **{f"docs/{i}.md": (None, "x\n") for i in range(n - 1)}}
        self.assertEqual(diffgate.problems(files(8)), [])
        self.refused(diffgate.problems(files(9)), "9 files (limit 8)")

    def test_edits(self):
        self.assertEqual(diffgate.edits("a\nb\nc\nd\n", "a\nx\nc\n"), [(["b"], ["x"]), (["d"], [])])
        self.assertEqual(diffgate.edits("a\nb\n", "a\nb\n"), [])
        self.assertEqual(diffgate.edits("a\na\n", "a\n"), [(["a"], [])])
        self.assertEqual(diffgate.edits(None, "a\n"), [([], ["a"])])
