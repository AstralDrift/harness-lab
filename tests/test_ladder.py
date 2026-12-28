import json
import sys
import subprocess
from pathlib import Path
from unittest import TestCase

from climb_lab import BRIEF, ClimbCase, TASKS, SECOND, edit, write
import fake_trials

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import climb


class Marks(TestCase):
    def test_unreachable_and_harm(self):
        self.assertIsNone(climb.miss_mark([1], 3, 2))
        self.assertEqual(climb.miss_mark([0, 0], 3, 2), "no difference")
        self.assertEqual(climb.miss_mark([1, 0], 2, 2), "better odds")
        self.assertEqual(climb.miss_mark([-1], 5, 1), "harm")
        self.assertEqual(climb.miss_mark([1, 0], 2, 1), "pass")


class Ladder(ClimbCase):
    def prepare_loop(self, name="pilot", extra=()):
        # Stand-in historical bug. The script under test still has to build a clean
        # control, demonstrate red and run the selected binary against the old tree.
        def git(*args):
            return subprocess.check_output(["git", "-C", str(self.awl), "-c", "user.name=t",
                                            "-c", "user.email=t@localhost", *args], text=True).strip()
        base = git("rev-parse", "HEAD")
        git("checkout", "-q", "-b", "fixture")
        with (self.awl / "src/agent.zig").open("a") as f:
            f.write('\ntest "historical" {\n    // BREAK_TEST\n}\n')
        git("commit", "-qam", "fixture")
        tests = git("rev-parse", "HEAD")
        git("checkout", "-q", "main")
        with (self.lab / "scripts/improver.py").open("a") as f:
            f.write(f'\nBASE = "{base}"\nTESTS = "{tests}"\nBUGS = [("src/agent.zig", "historical", "Repair the limit.")]\n')
        self.roles()
        project = self.here / "before"
        write(project / "src", "before")
        note = dict(task=TASKS[0], behavior="Ordering was inconsistent.", decision="Assumed insertion order.",
                    known="Only current code was checked.", confidence="high", cause="guess", result_sha256="f"*64)
        write(self.here / "miss", json.dumps(note))
        fake_trials.trial(self.here, "past", TASKS[-1])
        opts = dict(misses=[str(self.here / "miss")], solved=[str(next(self.here.glob("past/*/result.json")))],
                    min_fixed=1, min_wins=1, cases=[
                        dict(task=t, split=s, project=str(project), question="Is order required?", was_right=r, answer="yes")
                        for t, s in zip(TASKS, ("dev", "once")) for r in (False, True)])
        write(self.here / "config", json.dumps(opts))
        self.ok("init", name, "--local", "--ladder", str(self.here / "config"), "--awl", str(self.awl),
                "--base", "main", "--tasks", ",".join(TASKS), "--second-tasks", ",".join(SECOND), "--repeats", "1", *extra)
        self.outcomes(ref=["fail", 9000])

    def roles(self):
        self.model.reviews = [dict(analysis="Check ordering.", uncertainty="medium"), json.loads(BRIEF)]

    def test_all_rungs_and_resume(self):
        self.prepare_loop()
        reply = lambda x: f"open('.decision','w').write('{x}')"
        self.model.codes = [edit(), reply("no"), "raise SystemExit(1)"]
        self.fails(1, "loop", "pilot")
        self.assertFalse(self.ran())
        self.model.codes = [reply(x) for x in ["yes", "yes", "yes", "no", "yes", "yes", "yes"]] + ["pass", "pass"]
        self.ok("loop", "pilot")
        self.assertFalse(self.model.codes)
        state = self.state("pilot")
        self.assertEqual(state["history"][0]["result"], "fix")
        self.assertEqual(state["ref"]["sha256"], state["accepted"][0]["sha256"])
        self.assertEqual(len(self.ran()), 2 + 2*(len(TASKS)+len(SECOND)))

        self.roles()
        self.model.codes = ["assert 'Batch commands.' in open('/opt/awl').read()\n" + edit("Next edit.", False)]
        self.until("gate", "pilot")
        self.assertFalse(self.model.codes)
        self.assertIn("Next edit.", (self.lab / "climbs/pilot/candidates/002/r1/tree/src/agent.zig").read_text())

    def test_lint_feedback_reaches_worker(self):
        self.prepare_loop()
        self.model.codes = [edit("BREAK_LINT", False),
                            "assert 'lint failed' in sys.argv[-1]\n" + edit("retry", False).replace("and act. retry", "retry").replace("and act.", "BREAK_LINT")]
        self.until("review", "pilot")
        self.assertEqual(self.state("pilot")["gate_repairs"], 1)

    def test_regression_stops_before_whole_task(self):
        self.prepare_loop()
        self.model.codes = [edit(), "open('.decision','w').write('yes')", "open('.decision','w').write('no')"]
        self.ok("loop", "pilot")
        self.assertEqual(self.state("pilot")["history"][0]["result"], "harm")
        self.assertFalse(self.ran())
