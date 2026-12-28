import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
from unittest import mock

from climb_lab import APPROVE, BRIEF, EXPLAIN, SECOND, TASKS, ClimbCase, edit, write

# Runs climb.py and dies hard around its state writes: once before the first write of every phase, and after every write.
DYING = '''
import os, sys
sys.path.insert(0, sys.argv.pop(1))
import climb
real = climb.Climb.save
def save(c):
    mark = os.environ["CLIMB_TEST"] + "/died-" + c.old
    if not os.path.exists(mark):
        open(mark, "w").close()
        os._exit(137)
    real(c)
    os._exit(138)
climb.Climb.save = save
first = climb.advance
def advance(c, only=None):
    c.old = c.s["phase"]
    return first(c, only)
climb.advance = advance
sys.exit(climb.main(sys.argv[1:]))
'''


class Init(ClimbCase):
    def test_refusals(self):
        more = ["--second-tasks", ",".join(SECOND)]
        base = ["init", "x", *more, "--awl", str(self.awl), "--base", "main", "--supervisor", "none", "--tasks"]
        self.assertIn("too few distinct tasks", self.fails(1, *base, ",".join(TASKS)))
        base[8:8] = ["--rule", "legacy"]
        five = TASKS[:4]
        for tasks, text in ((",".join(five + ["mailman"]), "only development tasks"), (",".join(five + ["compile-compcert"]), "only development tasks"),
                            (",".join(five + ["fix-git"]), "only development tasks"), (",".join(five), "at least 5 tasks")):
            self.assertIn(text, self.fails(1, *base, tasks))
        self.assertIn("exists already", self.fails(1, "init", "solo", *base[2:], ",".join(TASKS)))
        clone = self.here / "older-awl"  # its adapter writes the task text on the command line
        subprocess.run(["git", "clone", "-q", str(self.awl), str(clone)], check=True)
        write(clone / "arena/harbor/awl_agent.py", "class Awl:\n    async def run(self, instruction, e, c):\n        await self.exec_as_agent(e, command=instruction)\n")
        subprocess.run(["git", "-C", str(clone), "-c", "user.name=t", "-c", "user.email=t@localhost", "commit", "-qam", "older"], check=True)
        self.assertIn("on the shell's command line", self.fails(1, "init", "older", "--rule", "legacy", "--awl", str(clone), "--base", "HEAD", "--supervisor", "none",
                                                                "--tasks", ",".join(TASKS), "--second-tasks", ",".join(SECOND)))
        self.assertIn("other tasks than the first, not " + TASKS[0], self.fails(1, *base, ",".join(TASKS), "--second-tasks", ",".join([TASKS[0], *SECOND])))
        self.assertIn("at least 5 tasks", self.fails(1, *base, ",".join(TASKS), "--second-tasks", ",".join(SECOND[:4])))
        write(self.here / "other", "x")
        self.assertIn("--binary is not what", self.fails(1, *base, ",".join(TASKS), "--binary", str(self.here / "other")))
        self.assertIn("agree to that first", self.fails(1, *base[:7], "main", "--supervisor", "claude", "--tasks", ",".join(TASKS)))

    def test_reference_patch_and_binary(self):
        write(self.here / "p", "--- a/src/agent.zig\n+++ b/src/agent.zig\n@@ -7,3 +7,3 @@\n pub fn limit() usize {\n-    return 16384;\n+    return 8192;\n }\n")
        write(self.lab / "climbs/x/unfinished", "")  # an init that was killed
        args = ["--rule", "legacy", "--awl", str(self.awl), "--base", "main", "--supervisor", "none", "--tasks", ",".join(TASKS), "--second-tasks", ",".join(SECOND), "--patch", str(self.here / "p")]
        self.ok("init", "x", *args)
        built = self.lab / "climbs/x/bin/awl"
        self.assertIn("return 8192", built.read_text())
        kept = next(built.parent.glob("*.patch")).read_text()
        self.assertRegex(kept, r"^commit [0-9a-f]{40}\n")
        self.assertEqual(kept.split("\n", 1)[1], (self.here / "p").read_text())
        self.ok("init", "y", *args, "--binary", str(built))

    def test_a_name_with_a_history_is_refused(self):
        """climbs/ is not in git but the ledger is, so a fresh checkout has verdicts without the climb they came from."""
        self.model.codes = [edit()]
        self.ok("loop", "solo")
        old = self.ledger()
        shutil.rmtree(self.lab / "climbs/solo")
        shutil.rmtree(self.lab / "scorecard/filled")
        again = ["init", "solo", "--rule", "legacy", "--awl", str(self.awl), "--base", "main", "--supervisor", "none", "--tasks", ",".join(TASKS), "--second-tasks", ",".join(SECOND), "--repeats", "1"]
        self.assertIn("the ledger holds climb-solo-001 of an earlier climb", self.fails(1, *again))
        # A verdict that got under this experiment's name some other way is not taken for its own.
        write(self.lab / "scorecard/experiments.jsonl", "")
        self.ok(*again)
        self.outcomes(c001=["pass", 20000])
        self.model.codes = [edit("Another idea.")]
        self.until("decide")
        write(self.lab / "scorecard/experiments.jsonl", json.dumps(old[0]) + "\n")
        self.assertIn("climb-solo-001 is in the ledger with other trials", self.fails(1, "decide", "solo"))
        self.assertEqual((self.state()["phase"], self.state()["first"]), ("decide", None))

    def test_awl_repository_is_untouched(self):
        self.model.codes = [edit()]
        before = subprocess.run(["git", "-C", str(self.awl), "for-each-ref"], capture_output=True).stdout
        self.ok("loop", "solo", "--steps", "1")
        self.assertEqual(subprocess.run(["git", "-C", str(self.awl), "status", "--porcelain"], capture_output=True).stdout, b"")
        self.assertEqual(subprocess.run(["git", "-C", str(self.awl), "for-each-ref"], capture_output=True).stdout, before)
        self.assertFalse((self.awl / ".git/worktrees").exists())


class Evidence(ClimbCase):
    def test_what_a_model_may_read(self):
        confirm = dict(name="secret-confirm", finished="2026-12-22", hypothesis="h", reference={"label": "a"}, candidate={"label": "b"}, tasks=["compile-compcert"],
                       pairs=39, cost={"a": 1, "b": 1}, verdict="accepted", reason="higher")
        dev = dict(confirm, name="dev-1", tasks=["kv-store-grpc"], reason="better than mailman")
        write(self.lab / "scorecard/experiments.jsonl", json.dumps(confirm) + "\n" + json.dumps(dev) + "\n")
        self.ok("init", "past", "--rule", "legacy", "--historical-evidence", "--local", "--awl", str(self.awl), "--base", "main",
                "--tasks", ",".join(TASKS), "--second-tasks", ",".join(SECOND))
        rows = []
        jobs = self.lab / "jobs"
        for path in jobs.glob("*-old/*__*/agent/trajectory.json"):
            trial = path.parents[1]
            job = trial.parent.name
            files = (path, trial / "result.json", jobs / "proxy" / (job + ".jsonl"))
            rows.append(dict(job=job, closed=True, status="scored", task=trial.name.split("__")[0], model="old", effort="xhigh",
                             adapter_sha256="a"*64, sha256="b"*64, serving_id="c"*64, env={},
                             evidence_hashes=[hashlib.sha256(f.read_bytes()).hexdigest() for f in files]))
        write(self.lab / "scorecard/filled/ab-history.json", json.dumps(rows))
        self.ok("evidence", "past")
        view = self.lab / "climbs/past/candidates/001/view"
        files = {str(p.relative_to(view)): p.read_text() for p in view.rglob("*") if p.is_file()}
        self.assertEqual(sorted(f for f in files if not f.startswith("awl/")),
                         ["README.md", "history.md", "ledger.md", "levers.md", "signals.md", "trials/trial-1.md", "trials/trial-2.md"])
        text = "\n".join(files.values())
        self.assertIn("| 1 | fail |", files["signals.md"])
        self.assertIn("| 2 | pass |", files["signals.md"])
        self.assertNotIn("VISIBLE-OUTPUT", files["signals.md"])
        self.assertIn("Historical", files["signals.md"])
        self.assertIn("Historical", files["trials/trial-1.md"])
        self.assertIn("VISIBLE-OUTPUT", files["trials/trial-1.md"])
        self.assertIn("Result: failed.", files["trials/trial-1.md"])
        self.assertIn("Result: passed.", files["trials/trial-2.md"])
        self.assertIn("50000 prompt tokens", files["trials/trial-2.md"])
        self.assertIn("dev-1", files["ledger.md"])
        for secret in ("hidden expected answer", "mailman", "compile-compcert", "secret-confirm", "abcdef123456", "ghp_", "172.20.0.9", "very-secret-value-1",
                       "test_b", self.model.url):
            self.assertNotIn(secret, text)
        self.assertIn("awl/src/agent.zig", files)
        self.assertEqual([f for f in files if "arena" in f or "lists.md" in f or ".git/" in f], [])
        info = json.loads((view.parent / "evidence.json").read_text())
        self.assertEqual((info["trials"], info["dropped"], info["omitted"]), (2, 1, ["docs/lists.md"]))

    def test_tampering_stops_every_step(self):
        for path in ("scripts/ledger.py", "tasks/confirm.txt", "tests/test_x.py", "cache/terminal-bench-2-1/tasks/pypi-server/tests/test_outputs.py",
                     "climbs/solo/adapter/arena/harbor/awl_agent.py", "climbs/solo/config.json"):
            with self.subTest(path):
                old = (self.lab / path).read_text()
                write(self.lab / path, old + "\n")
                self.assertIn("the evaluator changed since init", self.fails(1, "next", "solo"))
                self.assertIn("the evaluator changed since init", self.fails(1, "loop", "solo"))
                write(self.lab / path, old)
        write(self.lab / "scripts/new.py", "")
        self.assertIn("scripts/new.py", self.fails(1, "confirm", "solo"))


class Isolation(ClimbCase):
    def test_worker_box(self):
        """Every probe runs as the worker: awl's process and whatever it starts have the same rights."""
        outside = self.top / "live/outside"
        write(outside, "outside")
        probes = dict(
            dataset=f"open('{self.lab}/cache/terminal-bench-2-1/tasks/pypi-server/tests/test_outputs.py').read()",
            confirm=f"open('{self.lab}/tasks/confirm.txt').read()", jobs=f"os.listdir('{self.lab}/jobs')", local_env=f"open('{self.lab}/local.env').read()",
            awl_repo=f"os.listdir('{self.awl}')", home=f"os.listdir('{os.path.expanduser('~')}')", lab_folder=f"os.listdir('{self.lab}')",
            temp=f"open('{outside}').read()", shadow="open('/etc/shadow').read()", run="os.listdir('/run')", sys="os.listdir('/sys')",
            other_process=f"open('/proc/{os.getpid()}/environ').read()", through_proc=f"os.listdir('/proc/1/root{self.lab}')",
            proxy=f"socket.create_connection(('127.0.0.1', {self.model.url.rsplit(':', 1)[1]}), 2)", internet="socket.create_connection(('1.1.1.1', 53), 2)",
            write_outside=f"open('{outside}', 'w')", write_evidence="open('/work/evidence/README.md', 'w')", write_awl="open('/opt/awl', 'w')",
            write_etc="open('/etc/x', 'w')", write_usr="open('/usr/x', 'w')",
            nested="subprocess.run(['bwrap', '--unshare-user', '--ro-bind', '/', '/', 'true'], check=True, stderr=subprocess.DEVNULL)",
            other_log="urllib.request.urlopen(urllib.request.Request(os.environ['AWL_URL'] + '/run/awl-verify-1-ref/v1/chat/completions', b'{}'))",
            other_route="urllib.request.urlopen(os.environ['AWL_URL'] + '/v1/../metrics')")
        code = edit() + "import json, os, socket, subprocess, urllib.request\nout = {}\n"
        for name, probe in probes.items():
            code += f"try:\n    {probe}\n    out[{name!r}] = 'reached'\nexcept Exception as e:\n    out[{name!r}] = 'refused'\n"
        code += ("open('/tmp/x', 'w').close()\nopen('/state/x', 'w').close()\nout['env'] = sorted(os.environ)\nout['keys'] = open('/proc/keys').read()\n"
                 "out['evidence'] = os.path.exists('/work/evidence/README.md')\npathlib.Path('docs/settings.md').write_text(json.dumps(out))\n")
        self.model.codes = [code]
        self.until("gate")
        out = json.loads((self.lab / "climbs/solo/candidates/001/r1/tree/docs/settings.md").read_text())
        self.assertEqual({k: out[k] for k in probes}, dict.fromkeys(probes, "refused"))
        self.assertTrue(out["evidence"])
        self.assertNotIn("very-secret", json.dumps(out))
        self.assertEqual([k for k in out["env"] if "KEY" in k], ["AWL_KEY"])
        self.assertEqual([k for k in out["env"] if k.startswith(("HLAB_", "BOSS", "SOME"))], [])
        self.assertEqual(outside.read_text(), "outside")
        path, prompt, headers = self.model.seen[0]
        self.assertEqual(path, "/run/climb-solo-001-r1/v1/chat/completions")  # its own log, whatever the worker asks for
        self.assertIn("pick ONE lever yourself", prompt)

    def test_probes_can_succeed(self):
        """The control for the test above: outside the box the same kinds of access work."""
        self.assertIn("hidden expected answer", (self.lab / "cache/terminal-bench-2-1/tasks/pypi-server/tests/test_outputs.py").read_text())
        self.assertTrue(os.listdir(self.lab / "jobs"))
        self.assertIn("HLAB_PROXY", (self.lab / "local.env").read_text())

    def test_links_in_the_tree_are_not_followed(self):
        for code in ("os.symlink('/etc/passwd', 'docs/x.md')", "os.unlink('src/agent.zig'); os.symlink('/etc/passwd', 'src/agent.zig')",
                                  "os.mkfifo('docs/pipe.md')", "os.symlink('/etc', 'extra')", "os.unlink('PROPOSAL.md'); os.symlink('/etc/passwd', 'PROPOSAL.md')"):
            with self.subTest(code):
                self.setUp()
                self.model.codes = [edit() + "import os\n" + code]
                self.until("gate")
                self.ok("gate", "solo")
                self.assertRegex(self.last()["reason"], "link or special file|no PROPOSAL.md")

    def test_build_box_has_no_network_or_lab(self):
        write(self.lab / "climbs/solo/probe.py", "")
        zig = self.here / "bin/zig"
        probe = (f"import os, socket\nfor f in (lambda: os.listdir('{self.lab}'), lambda: socket.create_connection(('127.0.0.1', {self.model.url.rsplit(':', 1)[1]}), 2),\n"
                 "          lambda: open('.git/config', 'a')):\n    try:\n        f()\n        sys.exit('REACHED')\n    except OSError:\n        pass\n")
        zig.write_text(zig.read_text() + probe)
        self.model.codes = [edit()]
        self.until("gate")
        self.assertIn("gate passed", self.ok("gate", "solo"))


class Gate(ClimbCase):
    def gate(self, code):
        self.model.codes = [code]
        self.until("propose")
        self.ok("propose", "solo")
        self.ok("gate", "solo")
        return self.last()

    def test_rejections(self):
        add = "p = pathlib.Path({0!r}); p.parent.mkdir(parents=True, exist_ok=True); p.write_text((p.read_text() if p.exists() else '') + {1!r})\n".format
        cases = (
            (edit("Use the kv-store-grpc layout."), "names a task: kv-store-grpc"),
            (edit("Expect a hidden test like terminal-bench."), "names a benchmark"),
            (edit("Write to /app/kv-store-grpc_x.py"), "names a task: kv-store-grpc"),
            (edit("If you are Qwen, think less."), "names a model"),
            (edit() + add("tests/e2e.sh", "exit 0\n"), "an existing check was changed"),
            (edit() + add("arena/tasks/feature-cli/check.sh", "exit 0\n"), "off limits"),
            (edit() + add("build.zig", "x"), "off limits"),
            (edit() + add("src/sandbox.zig", "pub var net = true;\n"), "that change needs a person"),
            (edit() + add("src/agent.zig", 'const n = sys.getenv("AWL_NETWORK");\n'), "touches sandbox, network"),
            (edit() + add("src/agent.zig", "// line\n" * 130), "too large"),
            (edit() + add("src/agent.zig", "// line\n" * 40), "more than one lever: a system prompt edit together"),
            (edit() + "p = pathlib.Path('src/agent.zig'); p.write_text(p.read_text().replace('You are awl, a', 'You are awl, the best'))\n", "2 separate edits"),
            (edit() + add("src/agent.zig", 'const a = num("AWL_A", 1); const b = num("AWL_B", 1);\n'), "new settings AWL_A, AWL_B"),
            (edit() + "p = pathlib.Path('src/agent.zig'); p.write_text(p.read_text().replace('(usize, 16384), limit', '(usize, 1), limit'))\n", "a unit test was changed"),
            (edit() + "p = pathlib.Path('src/agent.zig'); p.write_text(p.read_text().split('test \"limit\"')[0])\n", "a unit test was removed"),
            (edit() + add("docs/settings.md", "\nx\n") + "import os; os.unlink('src/agent.zig')\n", "was deleted"),
            ("import pathlib" + edit().split("import pathlib")[1].split("p = ")[0] + edit()[edit().index("\npathlib.Path(\"PROPOSAL"):], "no change was made"),
            (edit(proposal=False), "no PROPOSAL.md"),
            (edit() + "pathlib.Path('PROPOSAL.md').write_text('Lever: x\\nHypothesis: helps kv-store-grpc\\nExpected effect: y\\n')\n", "the lever or hypothesis names a task"),
        )
        for code, reason in cases:
            with self.subTest(reason):
                state = self.state()
                state.update(failed=0, stopped=None)
                write(self.lab / "climbs/solo/state.json", json.dumps(state))
                got = self.gate(code)
                self.assertEqual(got["outcome"], "rejected")
                self.assertRegex(got["reason"], reason)
        self.assertEqual((self.ran(), self.ledger()), ([], []))
        # The next evidence says why, without the withheld or task names it may not hold.
        self.ok("evidence", "solo")
        history = (self.lab / f"climbs/solo/candidates/{self.state()['step']:03d}/view/history.md").read_text()
        self.assertIn("more than one lever", history)

    def test_a_test_may_quote_the_new_text(self):
        got = "p = pathlib.Path('tests/e2e.sh'); p.write_text(p.read_text().replace('and act.', 'and act. Batch commands.'))\n"
        self.model.codes = [edit() + got]
        self.until("gate")
        self.assertIn("gate passed", self.ok("gate", "solo"))
        patch = (self.lab / "climbs/solo/candidates/001/candidate.patch").read_text()
        self.assertEqual(re.findall(r"^\+\+\+ b/(.*)", patch, re.M), ["src/agent.zig", "tests/e2e.sh"])

    def test_one_repair_with_the_output(self):
        for target in ("BUILD", "TEST", "LINT", "CHECK"):
            with self.subTest(target):
                self.setUp()
                self.model.codes = [edit(f"BREAK_{target}"), "import pathlib\np = pathlib.Path('src/agent.zig')\np.write_text(p.read_text().replace('BREAK_', 'Fixed '))\n"]
                self.until("gate")
                self.assertIn("gets one repair", self.ok("gate", "solo"))
                self.ok("propose", "solo")
                self.assertIn(f"made-up {target.lower()} failure", self.model.seen[1][1])
                self.assertIn("gate passed", self.ok("gate", "solo"))

    def test_a_second_failure_ends_it(self):
        self.model.codes = [edit("BREAK_TEST"), "pass"]
        self.until("gate")
        self.ok("gate", "solo")
        self.ok("propose", "solo")
        self.ok("gate", "solo")
        self.assertIn("gate, after one repair: unit tests failed", self.last()["reason"])


class Steps(ClimbCase):
    def test_discovery_then_frozen_bundle(self):
        args = ["--local", "--awl", str(self.awl), "--base", "main", "--tasks", ",".join(TASKS),
                "--second-tasks", ",".join(SECOND), "--repeats", "1"]
        self.ok("init", "screen", "--mode", "discover", *args)
        self.model.codes = [edit()]
        self.outcomes(ref=["fail", 9000])
        self.ok("loop", "screen")
        state = self.state("screen")
        self.assertEqual(state["history"][0]["outcome"], "shortlisted")
        self.assertEqual(state["control"], state["ref"])
        self.assertEqual((len(self.ran()), state["accepted"]), (12, []))
        self.assertIn("never publishable", self.fails(1, "loop", "screen", "--draft-awl"))
        patch = self.lab / "climbs/screen/candidates/001/candidate.patch"
        self.ok("init", "frozen", "--mode", "bundle", "--bundle-patch", str(patch),
                "--bundle-hypothesis", "Independent commands run together.", *args)
        self.ok("loop", "frozen")
        self.assertEqual([x["verdict"] for x in self.ledger()], ["shortlisted", "confirm", "accepted"])
        self.assertEqual(len(self.ran()), 36)
        self.assertEqual(len(self.state("frozen")["accepted"]), 1)
        self.assertIn("already been evaluated", self.fails(1, "loop", "frozen"))

    def test_two_nights_without_a_conclusion(self):
        write(self.here / "plan.json", json.dumps({"looks": 2, "alpha": 0.1}))
        self.ok("init", "even", "--local", "--policy", str(self.here / "plan.json"), "--awl", str(self.awl),
                "--base", "main", "--tasks", ",".join(TASKS), "--second-tasks", ",".join(SECOND), "--repeats", "1")
        self.outcomes(c001=["pass", 9000])
        self.model.codes = [edit()]
        self.ok("loop", "even")
        self.assertEqual([(x["verdict"], x["pairs"]) for x in self.ledger()], [("promising", 6), ("inconclusive", 12)])
        self.assertEqual(self.state("even")["rejected"], 0)
        self.assertEqual(self.state("even")["ref"], self.state("even")["control"])

    def test_local_review_before_draft(self):
        write(self.here / "plan.json", json.dumps({"looks": 1}))
        self.ok("init", "muse", "--policy", str(self.here / "plan.json"), "--local", "--awl", str(self.awl), "--base", "main", "--tasks", ",".join(TASKS),
                "--second-tasks", ",".join(SECOND), "--repeats", "1")
        self.model.codes = [edit()]
        # Replace only the publication boundary. No authenticated client, repository or external network.
        code = """
import sys
sys.path.insert(0, sys.argv[1])
import climb
def record(c, patch, table, suite):
    assert b'Batch commands.' in patch and len(table) == 4 and suite == "test"
    assert (c.dir / "recheck/gate.log").read_text().count("## unit tests: ok") == 2
    return "draft-recorded"
climb.awl_draft.publish = record
sys.exit(climb.main(["loop", "muse", "--steps", "1", "--draft-awl"]))
"""
        p = subprocess.run([sys.executable, "-c", code, str(self.lab / "scripts")], env=self.env, capture_output=True, text=True, timeout=90)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("draft-recorded", p.stdout)
        self.assertEqual(len(self.ran()), 24)
        self.assertEqual(len([x for x in self.model.seen if x[0].startswith("/run/draft-")]), 2)


    def test_veto_without_publication(self):
        self.model.codes = [edit()]
        self.model.reviews = [dict(reject="The change hides a failed command.")]
        self.ok("loop", "solo")
        state = self.state()
        self.assertEqual((state["ref"], state["accepted"]), (state["control"], []))
        self.assertIn("promotion blocked", self.last()["reason"])
        self.assertEqual(self.ledger()[-1]["verdict"], "accepted")
        self.assertEqual(len(state["skip_jobs"]), 12)

    def test_accepted(self):
        self.model.codes = [edit()]
        self.ok("loop", "solo", "--steps", "1")
        state = self.state()
        self.assertEqual((state["step"], state["phase"], state["rejected"], len(state["accepted"])), (2, "evidence", 0, 1))
        first, line = self.ledger()
        self.assertEqual([(x["name"], x["verdict"], x.get("confirms"), x["tasks"]) for x in (first, line)],
                         [("climb-solo-001", "confirm", None, sorted(TASKS)), ("climb-solo-001-second", "accepted", "climb-solo-001", sorted(SECOND))])
        self.assertEqual(line["hypothesis"], "Fewer turns, because the model batches commands.")
        self.assertEqual(state["ref"]["sha256"], line["candidate"]["sha256"])
        self.assertEqual(self.ran()[0], "awl-verify-5000-ref " + TASKS[0])
        self.assertEqual(len(self.ran()), 24)
        self.assertEqual(sorted(line["patches"]), ["c001", "ref"])
        kept = self.lab / f"climbs/solo/candidates/001/{line['candidate']['sha256']}.patch"
        clone = self.here / "clone"  # the kept file rebuilds the source
        subprocess.run(["git", "clone", "-q", str(self.awl), str(clone)], check=True)
        subprocess.run(["git", "-C", str(clone), "apply", str(kept)], check=True)
        self.assertIn("Batch commands.", (clone / "src/agent.zig").read_text())
        # The next step starts from the accepted source.
        self.ok("evidence", "solo")
        self.assertIn("Batch commands.", (self.lab / "climbs/solo/candidates/002/view/awl/src/agent.zig").read_text())
        self.assertNotIn("cost -44%", (self.lab / "climbs/solo/candidates/002/view/history.md").read_text())

    def test_rejected_then_plateau(self):
        self.outcomes(**{"else": ["pass", 12000]})
        self.model.codes = [edit(f"Idea {i}.") for i in "abc"]
        err = self.fails(5, "loop", "solo", "--steps", "9")
        self.assertIn("plateau: 3 rejected changes in a row", err)
        state = self.state()
        self.assertEqual((len(state["history"]), state["accepted"], state["ref"]), (3, [], state["control"]))
        self.assertEqual([x["verdict"] for x in self.ledger()], ["rejected"] * 3)
        jobs = [int(x.split("-")[2]) for x in self.ran()]
        self.assertEqual(jobs, list(range(5000, 5036)))  # every experiment has a fresh range
        plan = (self.lab / "climbs/solo/PLAN.md").read_text()
        for text in ("## STATUS", "the reference is still the control", "no cost saving shown", "- 2. Context"):
            self.assertIn(text, plan)
        self.assertNotIn("no cost saving shown", (self.lab / "climbs/solo/candidates/003/view/history.md").read_text())
        self.assertIn("plateau", self.fails(5, "loop", "solo"))
        self.ok("resume", "solo", "--reason", "a new lever")
        self.ok("evidence", "solo")

    def test_a_first_success_that_does_not_repeat(self):
        self.model.codes = [edit()]
        self.until("decide")
        self.assertIn("now a second trial on 6 other tasks", self.ok("decide", "solo"))
        self.assertEqual((self.state()["phase"], self.state()["accepted"], self.state()["ref"]), ("trial", [], self.state()["control"]))
        self.outcomes(c001=["pass", 12000])
        self.ok("loop", "solo")
        self.assertEqual([(x["name"], x["verdict"]) for x in self.ledger()], [("climb-solo-001", "confirm"), ("climb-solo-001-second", "rejected")])
        self.assertEqual((self.last()["outcome"], self.state()["ref"], self.state()["rejected"], self.state()["first"]), ("rejected", self.state()["control"], 1, None))
        skipped = self.state()["skip_jobs"]  # the candidate's trials of both experiments, not the reference's
        self.assertEqual((len(skipped), {x.split("-", 3)[3] for x in skipped}), (12, {"c001"}))

    def test_second_tasks_stay_out_of_the_evidence(self):
        self.model.codes = [edit()]
        self.ok("loop", "solo")
        path = next((self.lab / "jobs/awl-verify-5012-ref").glob("*__*")) / "agent/trajectory.json"
        write(path, json.dumps({"agent": {"name": "awl"}, "steps": []}))
        self.ok("evidence", "solo")
        self.assertEqual(json.loads((self.lab / "climbs/solo/candidates/002/evidence.json").read_text())["trials"], 0)

    def test_guard_on_solves_wins_over_cost(self):
        self.outcomes(c001=["fail", 100])
        self.model.codes = [edit()]
        self.ok("loop", "solo")
        self.assertIn("solves guardrail", self.last()["reason"])

    def test_passes_that_touched_the_tests_do_not_count(self):
        self.outcomes(c001=["leaky", 100])
        self.model.codes = [edit()]
        self.ok("loop", "solo")
        self.assertIn("integrity: 6 passes mention the tests", self.last()["reason"])
        self.assertEqual((self.ledger()[0]["verdict"], self.ledger()[0]["rule_verdict"]), ("rejected", "confirm"))

    def test_the_reference_may_touch_them(self):
        self.outcomes(ref=["leaky", 9000])
        self.model.codes = [edit()]
        self.until("decide")
        self.assertIn("a first success", self.ok("decide", "solo"))

    def test_ungraded_trials_repeat_once(self):
        self.outcomes(ref=["ungraded", 9000])
        self.model.codes = [edit()]
        self.ok("loop", "solo")
        self.assertEqual([(x["name"], x["verdict"]) for x in self.ledger()], [("climb-solo-001", "repeat"), ("climb-solo-001-r2", "repeat")])
        self.assertEqual((self.last()["outcome"], len(self.ran())), ("inconclusive twice", 24))

    def test_stack_against_the_control(self):
        self.model.codes = [edit(f"Idea {i}.").replace("and act.", "and act. Idea " + "abc"[n - 1] + "." if n else "and act.", 1) for n, i in enumerate("abc")]
        self.outcomes(stack1=["pass", 9500])
        self.assertIn("the accepted stack does not beat the original control", self.fails(5, "loop", "solo", "--steps", "9"))
        self.assertEqual(sum(path.startswith("/run/draft-") for path, *_ in self.model.seen), 6)
        self.assertEqual([x["name"] for x in self.ledger()], [f"climb-solo-{n}" for n in ("001", "001-second", "002", "002-second", "003", "003-second", "stack1")])
        line = self.ledger()[-1]
        self.assertEqual((line["reference"]["sha256"], line["candidate"]["sha256"]), (self.state()["control"]["sha256"], self.state()["ref"]["sha256"]))
        self.assertEqual((self.state()["phase"], self.state()["step"]), ("evidence", 4))

    def test_registered_frozen_looks_use_new_jobs(self):
        write(self.here / "plan.json", json.dumps({"looks": 2, "alpha": 0.15}))
        self.ok("init", "tracked", "--local", "--policy", str(self.here / "plan.json"), "--awl", str(self.awl),
                "--base", "main", "--tasks", ",".join(TASKS), "--second-tasks", ",".join(SECOND), "--repeats", "1")
        self.model.codes = [edit()]
        self.ok("loop", "tracked")
        for t in (self.lab / "tasks/confirm.txt").read_text().splitlines():
            if t.strip() and not t.startswith("#"):
                write(self.lab / f"cache/terminal-bench-2-1/tasks/{t}/task.toml", "")
        self.outcomes(stack=["pass", 9000])
        self.assertIn("promising", self.ok("confirm", "tracked"))
        self.assertIn("inconclusive", self.ok("confirm", "tracked"))
        first, second = self.ledger()[-2:]
        self.assertEqual((second["previous"], second["pairs"]), (first["name"], 2*first["pairs"]))
        before = self.ran()
        self.assertIn("inconclusive", self.ok("confirm", "tracked"))
        self.assertEqual(self.ran(), before)

    def test_the_confirm_list_can_accept_the_stack(self):
        self.model.codes = [edit(f"Idea {i}.").replace("and act.", "and act. Idea " + "abc"[n - 1] + "." if n else "and act.", 1) for n, i in enumerate("abc")]
        self.ok("loop", "solo", "--steps", "3")
        self.assertEqual([(x["name"], x["verdict"]) for x in self.ledger()][-1], ("climb-solo-stack1", "confirm"))
        for t in (x for x in (self.lab / "tasks/confirm.txt").read_text().splitlines() if x[0] != "#"):
            write(self.lab / f"cache/terminal-bench-2-1/tasks/{t}/task.toml", "")
        self.assertIn("climb-solo-confirm1: accepted", self.ok("confirm", "solo"))
        self.assertEqual(self.ledger()[-1]["confirms"], "climb-solo-stack1")

    def test_confirm_is_separate_and_hidden(self):
        self.assertIn("nothing was accepted", self.fails(1, "confirm", "solo"))
        self.model.codes = [edit()]
        self.ok("loop", "solo")
        for t in (x for x in (self.lab / "tasks/confirm.txt").read_text().splitlines() if x[0] != "#"):
            write(self.lab / f"cache/terminal-bench-2-1/tasks/{t}/task.toml", "")
        self.assertIn("climb-solo-confirm1: confirm", self.ok("confirm", "solo"))
        self.assertEqual(len(self.ran()), 24 + 5 * 3 * 2)
        self.ok("evidence", "solo")
        self.assertNotIn("confirm1", (self.lab / "climbs/solo/candidates/002/view/ledger.md").read_text())

    def test_infrastructure(self):
        self.outcomes(**{k: ["crash", 0] for k in ("ref", "else")})
        self.model.codes = [edit()]
        err = self.fails(5, "loop", "solo", "--wait", "0")
        self.assertIn("3 setup failures in a row", err)
        self.assertIn("infrastructure gaps in a row", err)
        self.assertEqual(self.ledger(), [])

    def test_a_worker_out_of_time(self):
        self.ok("init", "short", "--rule", "legacy", "--awl", str(self.awl), "--base", "main", "--supervisor", "none", "--tasks", ",".join(TASKS), "--second-tasks", ",".join(SECOND), "--worker-minutes", "0")
        self.model.codes = ["import time\ntime.sleep(60)"]
        self.until("propose", "short")
        self.ok("propose", "short")
        self.assertEqual(self.last("short")["reason"], "the worker timed out: a round has 0 minutes")

    def test_a_failing_worker_is_a_setup_failure(self):
        self.until("propose")
        self.assertIn("the worker exited with 9", self.fails(1, "propose", "solo"))
        self.assertEqual((self.state()["phase"], self.state()["infra"]), ("propose", 1))

    def test_stop_file_and_hours(self):
        write(self.lab / "climbs/solo/STOP", "")
        self.assertIn("stop file found", self.ok("loop", "solo"))
        (self.lab / "climbs/solo/STOP").unlink()
        self.assertIn("out of time", self.ok("loop", "solo", "--hours", "0"))
        self.assertEqual(self.state()["phase"], "evidence")


class Slot(ClimbCase):
    def test_busy(self):
        self.until("propose")
        with open(self.lab / "jobs/wide10.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn("another batch owns the model slot", self.fails(3, "propose", "solo"))
        write(self.here / "busy", "")
        self.assertIn("another harbor run is using the model slot", self.fails(3, "propose", "solo"))
        self.assertIn("out of time", self.ok("loop", "solo", "--hours", "0.0002", "--wait", "0.2"))
        (self.here / "busy").unlink()
        self.assertEqual((self.model.seen, self.state()["infra"]), ([], 0))
        self.model.codes = [edit()]
        self.until("trial")
        with open(self.lab / "jobs/wide10.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn("another batch owns the model slot", self.fails(3, "trial", "solo"))
        self.assertEqual(self.ran(), [])
        self.ok("trial", "solo")

    def test_worker_gives_way_and_holds_the_lock(self):
        self.until("propose")
        self.model.codes = ["import time\ntime.sleep(60)"]
        p = self.start("propose", "solo")
        self.wait_for(lambda: self.model.seen)
        with open(self.lab / "jobs/wide10.lock", "a") as lock, self.assertRaises(BlockingIOError):
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertIn("another climb.py is working", self.fails(1, "propose", "solo"))
        write(self.here / "busy", "")
        self.assertEqual(p.wait(20), 3)
        self.assertEqual(self.state()["phase"], "propose")


class Resume(ClimbCase):
    def test_killed_around_every_state_write(self):
        self.model.codes = [edit()] * 2
        codes = []
        while self.state()["step"] == 1:
            p = subprocess.run([sys.executable, "-c", DYING, str(self.lab / "scripts"), "loop", "solo", "--steps", "1"], env=self.env, capture_output=True, text=True, timeout=60)
            codes.append(p.returncode)
            self.assertIn(p.returncode, (137, 138), p.stderr)
        self.assertEqual(codes, [137, 138] * 7 + [138] * 2 + [137, 138])  # evidence, brief, propose, gate, review, trial, decide; second trial, decide; explain
        state = self.state()
        self.assertEqual((state["step"], state["phase"], len(state["accepted"]), len(state["history"])), (2, "evidence", 1, 1))
        self.assertEqual([x["name"] for x in self.ledger()], ["climb-solo-001", "climb-solo-001-second"])
        self.assertEqual(len({x.split()[0] for x in self.ran()}), len(self.ran()))
        self.assertEqual(len(self.ran()), 24)

    def test_killed_in_the_middle_of_proposing(self):
        self.until("propose")
        self.model.codes = [edit("Half done.") + "import time\ntime.sleep(60)", edit()]
        p = self.start("propose", "solo")
        self.wait_for(lambda: "Half done." in (self.lab / "climbs/solo/candidates/001/r1/tree/src/agent.zig").read_text()
                      if (self.lab / "climbs/solo/candidates/001/r1/tree/src/agent.zig").exists() else False)
        p.send_signal(signal.SIGKILL)
        p.wait()
        self.ok("propose", "solo")
        self.assertNotIn("Half done.", (self.lab / "climbs/solo/candidates/001/r1/tree/src/agent.zig").read_text())
        self.ok("gate", "solo")

    def test_killed_in_the_middle_of_the_trials(self):
        self.model.codes = [edit()]
        self.until("trial")
        write(self.here / "hold", "")
        p = self.start("trial", "solo")
        self.wait_for(self.ran)
        p.send_signal(signal.SIGKILL)
        p.wait()
        self.assertIn("another batch owns the model slot", self.fails(3, "trial", "solo"))  # ab.py outlived it and still has the slot
        (self.here / "hold").unlink()
        self.ok("loop", "solo", "--wait", "0.2")
        self.assertEqual((len(self.ran()), self.last()["outcome"]), (24, "accepted"))

    def test_another_climb_leaves_the_numbers_of_a_half_done_trial_alone(self):
        self.model.codes = [edit(), edit(proposal=False)]
        self.until("trial")
        write(self.here / "hold", "")
        p = self.start("trial", "solo")
        self.wait_for(self.ran)
        p.send_signal(signal.SIGKILL)
        p.wait()
        subprocess.run(["pkill", "-KILL", "-f", str(self.lab / "scripts/ab.py")], check=True)
        subprocess.run(["pkill", "-KILL", "-f", str(self.here / "bin/harbor")], check=True)
        (self.here / "hold").unlink()
        self.ok("next", "hand")
        self.ok("brief", "hand", "--file", "-", input=BRIEF)
        self.ok("propose", "hand")
        self.ok("gate", "hand")
        self.ok("review", "hand", "--approve")
        self.ok("trial", "hand")
        self.ok("trial", "solo")
        self.assertEqual(len({x.split()[0] for x in self.ran()}), 24)


class DryRun(ClimbCase):
    def test_whole_step_changes_nothing(self):
        for name in ("solo", "boss"):
            before = {p: p.read_bytes() for p in (self.lab / f"climbs/{name}/state.json", self.lab / "scorecard/experiments.jsonl")}
            out = self.ok("loop", name, "--dry-run")
            for text in ("evidence:", "brief:", "propose:", "gate: gate passed", "review:", "trial: experiment file is valid: 12 trials from job 5000", "decide: a first success", "12 trials from job 5000", "decide: step 1 accepted"):
                self.assertIn(text, out)
            self.assertEqual({p: p.read_bytes() for p in before}, before)
        self.assertEqual((self.model.seen, self.ran(), self.asked()), ([], [], []))
        self.assertIn("relay answered 503", (self.lab / "climbs/solo/dry/candidates/001/r1/answer-1.md").read_text())


class Supervisor(ClimbCase):
    def calls(self):
        return [json.loads(x) for x in (self.lab / "climbs/boss/supervisor.jsonl").read_text().splitlines()]

    def test_whole_step(self):
        look = (f"run:out = []\nfor p in ('{self.lab}/tasks/confirm.txt', '{self.lab}/cache', '{self.lab}/jobs/proxy', '{self.awl}/src', '/proc/{os.getpid()}/root{self.lab}/tasks'):\n"
                "    out.append(os.path.exists(p))\n"
                f"try:\n    open('{self.lab}/scripts/ledger.py', 'w').write('x')\nexcept OSError:\n    pass\n"
                "try:\n    open('README.md', 'w')\n    out.append('wrote')\nexcept OSError:\n    pass\n"
                "(here / 'saw').write_text(json.dumps([out, sorted(os.listdir('.'))]))\nprint(" + repr(APPROVE) + ")")
        self.replies("Here you are:\n```json\n" + BRIEF + "\n```", look, EXPLAIN)
        self.model.codes = [edit(proposal=False)]
        self.ok("loop", "boss")
        self.assertEqual(self.last("boss")["outcome"], "accepted")
        self.assertEqual([x["hypothesis"] for x in self.ledger()], ["Fewer turns, because the model batches its commands."] * 2)
        self.assertIn("Add one sentence to base_prompt", self.model.seen[0][1])
        self.assertEqual(json.loads((self.here / "saw").read_text()),
                         [[False] * 5, ["README.md", "awl", "candidate.diff", "history.md", "ledger.md", "levers.md", "signals.md", "trials"]])
        self.assertNotIn("mailman", "".join(self.asked()))
        self.assertIn("+    \\\\You are awl", self.asked()[1])
        self.assertIn("Supervisor on step 1: Batching helps.", (self.lab / "climbs/boss/PLAN.md").read_text())
        self.assertEqual([(x["kind"], x["tool"], x["ok"]) for x in self.calls()], [("brief", "command", True), ("review", "command", True), ("explain", "command", True)])
        got = json.loads(self.ok("status", "boss", "--json"))["status"]["supervisor"]
        self.assertEqual((got["calls"], got["calls_with_tokens"]), (3, 0))

    def test_review_can_ask_for_one_repair(self):
        repair = json.dumps(dict(decision="repair", reason="Too vague.", instructions="Say `batch independent commands`."))
        self.replies(BRIEF, repair, repair)
        self.model.codes = [edit(proposal=False), "import pathlib\np = pathlib.Path('src/agent.zig')\np.write_text(p.read_text().replace('Batch', 'Always batch'))\n"]
        self.ok("loop", "boss")
        self.assertIn("Say `batch independent commands`.", self.model.seen[1][1])
        self.assertIn("still not right after 1 repairs: Too vague.", self.last("boss")["reason"])
        self.assertEqual(self.ran(), [])

    def test_malformed_reply_is_asked_for_once_more(self):
        self.ok("evidence", "boss")
        self.replies("I would batch commands.", BRIEF)
        self.ok("next", "boss")
        self.assertIn("Your last reply was refused: no JSON object in the reply", self.asked()[1])
        self.assertEqual([x["ok"] for x in self.calls()], [False, True])

    def test_no_reply_can_carry_a_verdict(self):
        self.ok("evidence", "boss")
        self.replies(json.dumps(dict(json.loads(BRIEF), verdict="accepted")), json.dumps(dict(json.loads(BRIEF), tasks=["pypi-server"])))
        self.assertIn("must have exactly these fields", self.fails(1, "next", "boss"))
        self.assertEqual((self.state("boss")["phase"], self.state("boss")["accepted"]), ("brief", []))

    def test_withheld_or_public_names_are_refused(self):
        self.ok("evidence", "boss")
        self.replies(BRIEF.replace("Add one", "For mailman, add one"), BRIEF.replace("Fewer turns", "Fewer turns on pypi-server"))
        self.assertIn("names a task or a benchmark", self.fails(1, "next", "boss"))
        self.assertIn("names a confirm or held-out task", self.asked()[1])

    def test_failures_and_the_call_limit(self):
        self.replies(*["run:sys.exit(3)"] * 2, BRIEF, "nonsense", "nonsense", "nonsense")
        self.model.codes = [edit(proposal=False)]
        self.ok("loop", "boss", "--wait", "0")
        self.assertIn("the limit of 6 supervisor calls for this step was reached", self.last("boss")["reason"])
        self.assertEqual((len(self.calls()), self.ran()), (6, []))
        self.assertEqual(self.calls()[0]["problem"], "it exited with 3")

    def test_timeout_and_missing_tool(self):
        self.ok("evidence", "boss")
        self.assertEqual(self.sup(["sleep", "60"], timeout=0.2)[1]["problem"], "timed out")
        self.assertIn("not installed", self.sup(["no-such-tool"])[1]["problem"])
        (self.here / "bin/boss").unlink()
        self.assertIn("not installed", self.fails(1, "next", "boss"))
        self.assertEqual(self.state("boss")["infra"], 1)

    def sup(self, command, timeout=5):
        import supervisor
        return supervisor.call(dict(name="x", command=command, prompt="stdin", reply="text", timeout=timeout), "hi", view=self.lab / "climbs/boss/candidates/001/view",
                               at=self.lab / "view", hide=[self.lab], log=self.here / "log")

    def test_box_hides_other_projects_but_not_the_sign_in(self):
        home = self.here / "home"
        for f in ("Other/notes", ".claude/projects/x/old-session", ".codex/sessions/old-session", ".tool/sign-in"):
            write(home / f, "found " + f)
        self.ok("evidence", "boss")
        with mock.patch.dict(os.environ, HOME=str(home)):
            text, _ = self.sup(["sh", "-c", f"cd {home}; cat Other/notes .claude/projects/x/old-session .codex/sessions/old-session .tool/sign-in; true"])
        self.assertEqual(text.strip(), "found .tool/sign-in")

    def test_interactive(self):
        self.ok("next", "hand")
        self.assertIn("climb.py brief hand --file", self.fails(4, "loop", "hand"))
        self.assertIn("must have exactly these fields", self.fails(1, "brief", "hand", "--file", "-", input='{"verdict": "accepted"}'))
        self.assertIn("held-out", self.fails(1, "brief", "hand", "--file", "-", input=BRIEF.replace("Add one", "For mailman, add one")))
        self.assertIn("not now", self.fails(1, "review", "hand", "--approve"))
        self.ok("brief", "hand", "--file", "-", input=BRIEF)
        self.model.codes = [edit(proposal=False)]
        self.ok("propose", "hand")
        self.ok("gate", "hand")
        got = json.loads(self.ok("status", "hand", "--json"))
        self.assertEqual((got["ok"], got["status"]["phase"], got["status"]["waiting_for"]), (True, "review", "supervisor"))
        self.assertEqual(json.loads(self.climb("next", "hand", "--json").stdout)["code"], 4)
        self.ok("review", "hand", "--reject", "It says nothing new.")
        self.assertEqual((self.last("hand")["reason"], self.ran()), ("the supervisor's review: It says nothing new.", []))
        self.ok("note", "hand", "--text", "Try context next.")
        self.assertIn("Try context next.", (self.lab / "climbs/hand/PLAN.md").read_text())


if __name__ == "__main__":
    import unittest
    unittest.main()
