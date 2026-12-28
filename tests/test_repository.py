"""Promises about the repository's own files that were only written down before."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import ab
import diffgate
import ledger
from score import read_list

LEDGER = "scorecard/experiments.jsonl"
BEFORE_THE_RULE = {"simple041"}  # accepted when one trial was enough
LOOSENED = {"todo041"}  # overridden to a milder verdict when that was allowed
# Not private: made-up home folders, git@github.com, and addresses in the domains reserved for examples.
PRIVATE = re.compile(r"/home/(?!(?:climb|user)\b)\w+|/Users/\w+"
                     r"|\b(?!git@github\.com\b)[\w.+-]+@(?!(?:[\w-]+\.)*example(?:\.(?:com|org))?(?!\.?[\w-]))[\w-]+\.[a-z]{2,}\b"
                     r"|\b192\.168\.\d+\.\d+|-----BEGIN [A-Z ]*PRIVATE KEY"
                     r"|\b(?:gh[pousr]_|github_pat_|hf_|sk-)\w{20,}")


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True).stdout


def lost_lines(old, new):
    """What went wrong between an earlier ledger and a later one. Lines may only be added, also by a merge of two branches."""
    rest = iter(new)
    return [x[:60] for x in old if x not in rest]


def ledger_problems(lines):
    """Lines that ledger.py could not have written."""
    out, before = [], {}
    for x in lines:
        name, first = x["name"], before.get(x.get("confirms"))
        if name in before:
            out.append(f"{name} appears twice")
        if x["verdict"] not in ledger.STRICT:
            out.append(f"{name}: no such verdict")
        elif "rule_verdict" in x and ledger.STRICT.index(x["verdict"]) <= ledger.STRICT.index(x["rule_verdict"]) and name not in LOOSENED:
            out.append(f"{name}: overridden to a milder verdict")
        if x["verdict"] == "accepted" and "confirms" not in x and name not in BEFORE_THE_RULE:
            out.append(f"{name}: accepted after one trial")
        if "confirms" in x:
            if not first or first["verdict"] not in ("accepted", "confirm"):
                out.append(f"{name}: confirms no first success")
            elif set(first.get("used", first["tasks"])) & set(x.get("used", x["tasks"])) or any(first[k][f] != x[k][f] for k in ("reference", "candidate") for f in ("sha256", "env")) \
                    or first["price"] != x["price"]:
                out.append(f"{name}: not the same change on other tasks")
        before[name] = x
    return out


class Repository(TestCase):
    def versions(self, path):
        """The file in every commit that changed it, oldest first."""
        try:
            if git("rev-parse", "--is-shallow-repository").strip() != "false":
                raise OSError
            return [git("show", f"{c}:{path}") for c in git("log", "--reverse", "--format=%H", "--", path).split()]
        except (OSError, subprocess.CalledProcessError):
            if os.environ.get("CI"):
                self.fail("no git history to compare with")
            self.skipTest("no git history to compare with")

    def test_the_ledger_only_grows(self):
        now = (ROOT / LEDGER).read_text().splitlines()
        for old in self.versions(LEDGER):
            self.assertEqual(lost_lines(old.splitlines(), now), [])
        self.assertEqual(lost_lines(["a", "b"], ["a", "c", "b"]), [])
        self.assertEqual((lost_lines(["a", "b"], ["a", "B"]), lost_lines(["a", "b"], ["b"])), (["b"], ["a", "b"]))

    def test_no_line_is_written_by_hand(self):
        lines = [json.loads(x) for x in (ROOT / LEDGER).read_text().splitlines()]
        self.assertEqual(ledger_problems(lines), [])
        new = dict(lines[-1], name="new")
        for change, problem in ((dict(verdict="accepted"), "accepted after one trial"), (dict(verdict="accepted", confirms="simple041"), "not the same change"),
                                (dict(verdict="accepted", confirms="gone"), "confirms no first success"), (dict(verdict="accepted", rule_verdict="rejected"), "milder verdict"), (dict(verdict="confirm", rule_verdict="repeat"), "milder verdict"),
                                (dict(name="simple041"), "appears twice"), (dict(verdict="good"), "no such verdict")):
            self.assertIn(problem, " ".join(ledger_problems([*lines, {**new, **change}])))

    def test_frozen_lists_take_no_new_task(self):
        """A task may leave a frozen list, when it has informed a change. None may enter one."""
        for name in ("confirm", "heldout"):
            now = set(read_list(ROOT / f"tasks/{name}.txt"))
            for old in self.versions(f"tasks/{name}.txt"):
                self.assertEqual(now - set(old.splitlines()), set())

    def test_no_withheld_name_where_a_model_reads(self):
        pattern = diffgate.task_pattern(read_list(ROOT / "tasks/confirm.txt") + read_list(ROOT / "tasks/heldout.txt"))
        files = [p for d in ("prompts", "skills", "scripts") for p in (ROOT / d).rglob("*") if p.is_file() and p.suffix != ".pyc"]
        for p in [*files, *ROOT.glob("*.md"), *(ROOT / "scorecard").glob("*.md")]:
            self.assertEqual(set(pattern.findall(p.read_text())), set(), p.name)

    def test_an_argument_that_may_be_missing_can_follow_an_option(self):
        """Python 3.12.3, which Ubuntu 24.04 has, takes such an argument as missing once an option came first, unless the two may be mixed."""
        for p in [*(ROOT / "scripts").glob("*.py"), ROOT / "tests/run.py"]:
            text = p.read_text()
            if re.search(r"""add_argument\("[a-z]\w*",[^\n]*nargs="[?*]""", text):
                self.assertNotIn(".parse_args(", text, p.name)

    def test_the_pins_are_the_same_everywhere(self):
        for name in ("PROTOCOL.md", "scripts/light.sh"):
            for pin in (ab.HARBOR, ab.DATASET):
                self.assertIn(pin, (ROOT / name).read_text(), name)

    def test_nothing_private(self):
        for name in git("ls-files", "-z").split("\0"):
            if name and (ROOT / name).is_file():
                self.assertEqual(PRIVATE.findall((ROOT / name).read_text()), [], name)

    def test_what_counts_as_private(self):
        for text in ("/home/" + "dana/x", "/home/" + "users/x", "dana@" + "mail.com", "Dana <d.x+y@" + "a-b.org>", "x@" + "example.company", "x@" + "example.net", "x@" + "my-example.com",
                     "git@" + "gitlab.com", "x@" + "example.com.evil.io"):
            self.assertTrue(PRIVATE.search(text), text)
        for text in ("/home/user/x", "/home/climb", "git@github.com:a/b", "sam@example.com", "sam@example.org.", "deploy@docs.ledger.example:/var"):
            self.assertIsNone(PRIVATE.search(text), text)

    def test_a_fresh_clone_has_the_folder_a_command_writes_to(self):
        """The shell opens `> cache/FILE` before the command runs that would create cache/, which git ignores."""
        for block in re.findall(r"^```bash\n(.*?)^```", (ROOT / "README.md").read_text(), re.M | re.S):
            before, writes, _ = block.partition("> cache/")
            if writes:
                self.assertIn("mkdir -p cache\n", before)

    def test_what_the_documents_point_to_exists(self):
        for p in ROOT.rglob("*.md"):
            if {"cache", "jobs", "climbs", "filled"} & set(p.relative_to(ROOT).parts):
                continue
            if any(p.is_relative_to(ROOT / "research" / x) for x in ("notes", "ablation")) or p == ROOT / "research/LOG.md":
                continue  # records from awl, kept as written: they name awl's files of that time
            text = p.read_text()
            for link in re.findall(r"\]\((?!https?:|#)([^)#\s]+)", text):
                self.assertTrue((p.parent / link).exists(), f"{p.name}: {link}")
            for name in re.findall(r"(?<![\w/.-])(?:scripts|tasks|prompts|compose)/[\w./-]+\.(?:py|sh|txt|md|json)\b", text):
                self.assertTrue((ROOT / name).exists() or (p.parent / name).exists(), f"{p.name}: {name}")


if __name__ == "__main__":
    import unittest
    unittest.main()
