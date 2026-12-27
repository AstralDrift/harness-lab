"""No external credentials or services. Git is real, the repository is disposable."""
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ab
import awl_draft as draft
import climb

PLAN = dict(risk="Check whether truncation loses the trailing line", suite="test")
OK = dict(decision="approve", coverage="The suffix slice includes the trailing line.", reason="The trailing line is retained on both paths.")


class Draft(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = self.root = Path(tmp.name)
        self.patch = b"diff --git a/src/a.zig b/src/a.zig\n--- a/src/a.zig\n+++ b/src/a.zig\n@@ -1 +1 @@\n-old\n+new\n"
        binary = root / "awl"
        binary.write_bytes(b"new")
        change = root / "change.patch"
        change.write_bytes(self.patch)
        ref = dict(sha256=ab.sha256(binary), binary=str(binary), patch=str(change))
        state = dict(stopped=None, phase="evidence", kind="step", ref=ref, control=dict(patch=None, sha256="0"*64),
                     accepted=[dict(step=1, name="two", sha256=ref["sha256"])])
        conf = dict(retain_solves=True, supervisor=dict(name="none"), model="muse-glimmer-1.5", effort="xhigh", base="a"*40,
                    tasks=list("abcdef"), second=list("ghijkl"))
        self.c = SimpleNamespace(dir=root, conf=conf, dry=False, s=state, verify=mock.Mock(), clean=lambda x: x, ledger=root/"ledger")
        self.record()

    def record(self):
        c = self.c
        source = hashlib.sha256(f"commit {c.conf['base']}\n".encode() + self.patch).hexdigest()
        first = dict(name="one", verdict="confirm", model=c.conf["model"], effort="xhigh", retain_solves=True, lost=0, gaps=0, pairs=6,
                     used=c.conf["tasks"], tasks=c.conf["tasks"], reference=dict(sha256="0"*64, env={}, label="r"),
                     candidate=dict(sha256=c.s["ref"]["sha256"], env={}, label="b"), patches={"b": source}, solves=dict(r=5, b=5),
                     cost=dict(r=100, b=70), price=[0.15, 0.03, 0.5])
        second = dict(first, name="two", confirms="one", verdict="accepted", used=c.conf["second"], tasks=c.conf["second"])
        c.ledger.write_text(json.dumps(first) + "\n" + json.dumps(second) + "\n")

    def test_source_and_evidence(self):
        self.assertEqual(draft.candidate(self.c)[0], self.patch)
        for key, value in (("lost", 1), ("retain_solves", False), ("pairs", 5), ("gaps", 1), ("price", [1, 1, 1])):
            self.record()
            a, b = map(json.loads, self.c.ledger.read_text().splitlines())
            self.c.ledger.write_text(json.dumps(a | {key: value}) + "\n" + json.dumps(b))
            with self.assertRaises(ab.Refused):
                draft.candidate(self.c)
        self.record()
        (self.root / "change.patch").write_bytes(b"other")
        with self.assertRaises(ab.Refused):
            draft.candidate(self.c)

    def test_no_dry_or_stopped_publication(self):
        self.c.dry = True
        with self.assertRaises(ab.Refused):
            draft.candidate(self.c)
        self.c.dry = False
        (self.root / "STOP").touch()
        with self.assertRaises(ab.Refused):
            draft.candidate(self.c)

    def test_review(self):
        retest = mock.Mock()
        with mock.patch.object(draft, "ask", side_effect=[PLAN, OK]) as ask:
            for _ in range(2):
                self.assertEqual(draft.review(self.c, self.patch, retest, climb.write_json), "test")
            self.assertEqual(ask.call_count, 2)
            retest.assert_called_once()
            self.assertEqual(retest.call_args.args[0], "test")

    def test_no_shell_or_repeated_vote(self):
        retest = mock.Mock()
        with mock.patch.object(draft, "ask", side_effect=[dict(PLAN, suite="test && true"), PLAN, dict(decision="reject", reason=OK["reason"])]) as ask:
            for _ in range(3):
                with self.assertRaises(ab.Refused):
                    draft.review(self.c, self.patch, retest, climb.write_json)
            self.assertEqual(ask.call_count, 3)
            retest.assert_called_once()

    def test_no_verdict_after_test_failure(self):
        with mock.patch.object(draft, "ask", return_value=PLAN) as ask, self.assertRaises(ab.Refused):
            draft.review(self.c, self.patch, mock.Mock(side_effect=ab.Refused("build failed")), climb.write_json)
        ask.assert_called_once()

    def test_private_proxy_only(self):
        with mock.patch.dict(os.environ, HLAB_PROXY="https://example.com"), self.assertRaises(ab.Refused):
            draft.ask(self.c.conf, self.patch, [])

    def test_loop_publication_is_opt_in(self):
        c = self.c
        c.s.update(step=1, accepted=[])
        args = SimpleNamespace(command="loop", steps=1, hours=1, wait=1, draft_awl=True)

        def finish(c, *unused):
            c.s["accepted"].append({})
            c.s["step"] += 1
            return "done"

        with mock.patch.object(climb, "draft_awl", return_value="draft") as publish, mock.patch.object(climb, "loop") as loop:
            loop.return_value = "no step"
            climb.act(c, args)
            publish.assert_not_called()
            loop.side_effect = finish
            self.assertEqual(climb.act(c, args), "done\ndraft")
            args.draft_awl = False
            self.assertEqual(climb.act(c, args), "done")
            publish.assert_called_once()

    def test_no_publish_without_review(self):
        self.c.lab = self.root
        (self.root / "jobs").mkdir()
        with mock.patch.object(ab, "other_harbor", return_value=False), mock.patch.object(draft, "publish") as publish, \
                mock.patch.object(draft, "ask", return_value={"reject": "unsafe"}):
            with self.assertRaises(ab.Refused):
                climb.draft_awl(self.c)
            publish.assert_not_called()

    def test_draft_and_interrupted_push(self):
        run = draft.run
        repo = self.root / "repo"
        repo.mkdir()
        run(repo, "git", "init", "-q", "-b", "main")
        for key, value in (("user.name", "test"), ("user.email", "test@localhost")):
            run(repo, "git", "config", key, value)
        (repo / "src").mkdir()
        (repo / "src/a.zig").write_text("old\n")
        (repo / "tests").mkdir()
        hook = repo / "tests/push_check.sh"
        hook.write_text('#!/bin/sh\ntest "$1" = --install\n')
        hook.chmod(0o755)
        run(repo, "git", "add", ".")
        run(repo, "git", "commit", "-qm", "base")
        self.c.conf.update(awl=str(repo), base=run(repo, "git", "rev-parse", "HEAD"))
        attempts = []

        def fake(path, *args, data=None):
            if args[0] != "gh":
                return run(path, *args, data=data)
            if args[2] == "list":
                return '[]' if len(attempts) < 2 else '[{"url":"draft","isCrossRepository":false}]'
            self.assertEqual(args[:4], ("gh", "pr", "create", "--draft"))
            self.assertIn("AstralDrift/awl", args)
            attempts.append(args)
            if len(attempts) == 1:
                raise ab.Refused("interrupted")
            return "draft"

        with mock.patch.object(draft, "REMOTE", str(repo)), mock.patch.object(draft, "run", fake):
            with self.assertRaisesRegex(ab.Refused, "interrupted"):
                draft.publish(self.c, self.patch, ["one", "two"], "test")
            for _ in range(2):
                self.assertEqual(draft.publish(self.c, self.patch, ["one", "two"], "test"), "draft")
        self.assertEqual(len(attempts), 2)
        self.assertEqual(run(repo, "git", "rev-parse", "main"), self.c.conf["base"])
        self.assertEqual(run(repo, "git", "rev-list", "--count", "--all"), "2")
