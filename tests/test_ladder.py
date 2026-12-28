import json
import subprocess
import sys
from pathlib import Path
from unittest import TestCase

from climb_lab import BRIEF, ClimbCase, TASKS, SECOND, edit, write
import fake_trials

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import climb


def reply(text):
    return f"open('.decision','w').write('{text}')"


def passing(tasks=1):
    """Replies for one decision set: of each task's three decisions one is fixed and two stay right. The arm that goes first alternates."""
    pairs = [("no", "yes"), ("yes", "yes"), ("no", "no")] * tasks  # (unchanged, changed)
    return [reply(x) for i, pair in enumerate(pairs) for x in (pair[::-1] if i % 2 else pair)]


class Marks(TestCase):
    def test_unreachable_and_harm(self):
        self.assertIsNone(climb.miss_mark([1], 3, 2))
        self.assertEqual(climb.miss_mark([0, 0], 3, 2), "no difference")
        self.assertEqual(climb.miss_mark([1, 0], 2, 2), "better odds")
        self.assertEqual(climb.miss_mark([1, 0], 2, 1), "pass")

    def test_a_lost_pair_counts_against_the_wins(self):
        """A third of the missed tasks are solved when unchanged awl tries again, so one lost pair is often luck, but it is never free."""
        self.assertIsNone(climb.miss_mark([-1], 5, 1))
        self.assertEqual(climb.miss_mark([-1, 1, 1, 0], 4, 1), "pass")
        self.assertEqual(climb.miss_mark([1, -1, 0], 3, 1), "no difference")
        self.assertEqual(climb.miss_mark([-1, 0, 0], 3, 1), "harm")


class Ladder(ClimbCase):
    def prepare_loop(self, name="pilot", extra=(), targets=1, wins=1):
        # Stand-in historical bug. The script under test still has to build a clean control, show the test red
        # and run the selected binary on the old source.
        git = lambda *args: subprocess.check_output(["git", "-C", str(self.awl), "-c", "user.name=t", "-c", "user.email=t@localhost", *args], text=True).strip()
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
        for task in TASKS[:targets]:
            write(self.here / f"miss-{task}", json.dumps(dict(
                task=task, behavior="Ordering was inconsistent.", decision="Assumed insertion order.",
                known="Only current code was checked.", confidence="high", cause="guess", result_sha256="f"*64)))
        fake_trials.trial(self.here, "past", TASKS[-1])
        opts = dict(misses=[str(self.here / f"miss-{t}") for t in TASKS[:targets]],
                    solved=[str(next(self.here.glob("past/*/result.json")))], min_fixed=1, min_wins=wins, cases=[
                        dict(task=t, split=s, project=str(project), question="Is order required?", was_right=r, answer=a)
                        for t, s in [*((t, "dev") for t in TASKS[:targets]), (TASKS[-2], "once")]
                        for r, a in ((False, "yes"), (True, "yes"), (True, "no"))])
        write(self.here / "config", json.dumps(opts))
        self.ok("init", name, "--local", "--ladder", str(self.here / "config"), "--awl", str(self.awl),
                "--base", "main", "--tasks", ",".join(TASKS), "--second-tasks", ",".join(SECOND), "--repeats", "1", *extra)
        self.outcomes(ref=["fail", 9000])

    def roles(self):
        self.model.reviews = [dict(analysis="Check ordering.", uncertainty="medium"), json.loads(BRIEF)]

    def to_misses(self, **kw):
        """Up to the third rung, with both decision sets passed."""
        self.prepare_loop(**kw)
        self.model.codes = [edit(), *passing(kw.get("targets", 1)), *passing()]
        self.until("trial", "pilot")
        while self.state("pilot")["rung"] != "misses":
            self.ok("next", "pilot")
        self.assertFalse(self.model.codes)

    def test_dry_run_climbs_every_rung_and_changes_nothing(self):
        self.prepare_loop()
        self.model.reviews.clear()
        before = (self.lab / "climbs/pilot/state.json").read_bytes()
        out = self.ok("loop", "pilot", "--dry-run")
        at = [out.index(x) for x in ("gate: gate passed", "development decisions passed", "next: paired missed tasks", "paired misses passed",
                                     "decide: a first success", "decide: step 1 accepted")]
        self.assertEqual(at, sorted(at))
        self.assertEqual((self.lab / "climbs/pilot/state.json").read_bytes(), before)
        self.assertEqual((self.model.seen, self.ran()), ([], []))
        self.assertFalse((self.lab / "climbs/private").exists(), "a dry run used up the one-use set")
        dry = self.lab / "climbs/pilot/dry"
        counts = json.loads(next(dry.glob("used/*/summary.json")).read_text())
        self.assertEqual((counts["fixed"], counts["kept_right"], counts["harm"]), (1, 2, 0))
        self.assertEqual([json.loads(p.read_text())["gates"] for p in dry.glob("repairs/*/*/summary.json")], [["unchanged"]] * 2)

    def test_all_rungs_and_resume(self):
        self.prepare_loop()
        self.model.codes = [edit(), passing()[0], "raise SystemExit(1)"]
        self.until("trial", "pilot")
        self.fails(1, "next", "pilot")
        self.assertFalse(self.ran())
        self.model.codes = [*passing()[1:], *passing(), "pass", "pass"]  # the last two: neither awl repairs the old bug
        self.ok("loop", "pilot")
        self.assertFalse(self.model.codes)
        state = self.state("pilot")
        self.assertEqual(state["history"][0]["result"], "fix")
        self.assertEqual(state["ref"]["sha256"], state["accepted"][0]["sha256"])
        self.assertEqual(len(self.ran()), 2 + 2*(len(TASKS)+len(SECOND)))

        self.roles()  # the accepted awl writes the next change
        self.model.codes = ["assert 'Batch commands.' in open('/opt/awl').read()\n" + edit("Next edit.", False)]
        self.until("gate", "pilot")
        self.assertFalse(self.model.codes)
        self.assertIn("Next edit.", self.source(2, 1))

    def source(self, step, round):
        return (self.lab / f"climbs/pilot/candidates/{step:03d}/r{round}/tree/src/agent.zig").read_text()

    def test_change_that_forgets_a_repair_is_not_kept(self):
        self.to_misses()
        before = self.state("pilot")["ref"]
        repair = "import pathlib\np = pathlib.Path('src/agent.zig')\np.write_text(p.read_text() + '// REPAIRED\\n')\n"
        self.model.codes = [repair, "pass"]  # the old awl repairs the bug, the new one does not
        self.until("explain", "pilot")
        self.assertFalse(self.model.codes)
        state = self.state("pilot")
        self.assertEqual((state["history"][0]["result"], state["ref"], state["accepted"]), ("harm", before, []))
        scores = [json.loads(p.read_text())["gates"] for p in (self.lab / "climbs/pilot/repairs").glob("*/*/summary.json")]
        self.assertEqual(sorted(scores), [["fixed"], ["unchanged"]])

    def test_writer_sees_the_whole_source_and_the_gate_errors(self):
        self.prepare_loop()
        self.model.codes = [edit("BREAK_LINT", False),
                            "assert 'lint failed' in sys.argv[-1]\nassert 'BREAK_LINT' in open('src/agent.zig').read()\n"
                            "import pathlib\np = pathlib.Path('src/agent.zig')\np.write_text(p.read_text().replace('BREAK_LINT', 'Fine now.'))"]
        self.until("review", "pilot")
        self.assertEqual(self.state("pilot")["gate_repairs"], 1)
        self.assertIn("and act. Fine now.", self.source(1, 2))

    def test_writer_runs_the_checks_while_it_works(self):
        self.prepare_loop()
        look = "import subprocess\nseen = subprocess.run(['zig', 'build', 'lint'], capture_output=True, text=True).stderr\n"
        self.model.codes = [edit("BREAK_LINT", False) + look + "assert 'made-up lint failure' in seen, seen\np.write_text(p.read_text().replace('BREAK_LINT', 'Fine.'))"]
        self.until("review", "pilot")
        self.assertEqual(self.state("pilot")["gate_repairs"], 0)
        self.assertIn("zig build test", self.model.seen[-1][1])

    def test_malformed_role_reply_is_asked_again(self):
        self.prepare_loop()
        self.model.reviews.insert(1, dict(lever="only this"))
        self.ok("next", "pilot")
        self.assertIn("role propose", self.fails(1, "next", "pilot"))
        self.ok("next", "pilot")
        self.assertEqual(self.state("pilot")["phase"], "propose")
        self.assertIn("You are awl", self.model.seen[-1][1] + json.dumps(json.loads(
            (self.lab / "climbs/pilot/candidates/001/roles/propose/input.json").read_text())))

    def test_failed_worker_is_tried_again(self):
        self.prepare_loop()
        self.model.codes = ["raise SystemExit(1)", edit("Again.", False)]
        self.until("propose", "pilot")
        self.fails(1, "next", "pilot")
        self.ok("next", "pilot")
        self.assertIn("Again.", self.source(1, 1))

    def test_cloud_writer_by_file(self):
        self.prepare_loop(extra=("--cloud-role", "write", "--allow-cloud"))
        self.until("propose", "pilot")
        self.fails(4, "next", "pilot")
        roles = self.lab / "climbs/pilot/candidates/001/roles"
        source = json.loads((roles / "write-1/input.json").read_text())["source"]["src/agent.zig"]
        write(roles / "write-1/output.json", "not JSON")
        self.assertIn("replace", self.fails(4, "next", "pilot"))
        write(roles / "write-1/output.json", json.dumps({"src/agent.zig": source.replace("and act.", "and act. Batch."), "src/new.zig": "// BREAK_LINT\n"}))
        self.ok("next", "pilot")
        self.ok("next", "pilot")  # the gate, which finds the lint error
        self.fails(4, "next", "pilot")
        write(roles / "write-2/output.json", json.dumps({"src/new.zig": "// fine\n"}))
        self.ok("next", "pilot")
        self.assertIn("Batch.", self.source(1, 2))  # the first round's edit is still there
        self.assertFalse(self.model.codes or any("/run/climb-" in x[0] for x in self.model.seen))

    def test_regression_stops_before_whole_task(self):
        self.prepare_loop()
        self.model.codes = [edit(), reply("yes"), reply("no")]
        self.ok("loop", "pilot")
        self.assertEqual(self.last("pilot")["result"], "harm")
        self.assertFalse(self.ran())

    def test_no_gain_stops_early_and_is_no_better_odds(self):
        self.to_misses(targets=2, wins=2)
        self.outcomes(ref=["fail", 9000], c001=["fail", 9000])
        self.ok("next", "pilot")
        self.assertEqual(self.last("pilot")["result"], "no difference")
        self.assertEqual(len(self.ran()), 2)  # the second pair could not reach the mark any more

    def test_bundle_without_gain_is_no_better_odds(self):
        self.to_misses()
        self.ok("next", "pilot")
        self.outcomes()  # from here on both arms solve everything
        self.until("explain", "pilot")
        self.assertEqual(self.last("pilot")["result"], "no difference")

    def test_interrupted_between_the_arms(self):
        self.to_misses()
        write(self.here / "hold", "")
        p = self.start("next", "pilot")
        self.wait_for(lambda: self.ran())
        write(self.lab / "climbs/pilot/STOP", "")
        (self.here / "hold").unlink()
        self.assertEqual(p.wait(20), 1)
        self.assertEqual(len(self.ran()), 1)
        (self.lab / "climbs/pilot/STOP").unlink()
        self.ok("next", "pilot")
        self.assertEqual(self.state("pilot")["rung"], "bundle")
        self.assertEqual(len({x.split()[0] for x in self.ran()}), len(self.ran()), "a finished trial ran again")

    def test_missing_trial_ends_the_step_after_one_retry(self):
        self.to_misses(targets=2)
        self.outcomes(ref=["fail", 9000], **{"c001": ["crash", 0], "c001-again": ["crash", 0]})
        self.ok("next", "pilot")
        self.assertEqual(self.last("pilot")["result"], "not measured")
        self.assertEqual([x.split()[0].rpartition("c001")[2] for x in self.ran() if "c001" in x], ["", "-again"])
        self.until("evidence", "pilot")

    def test_one_machine_failure_is_tried_again(self):
        self.to_misses()
        self.outcomes(ref=["fail", 9000], c001=["crash", 0])
        self.ok("next", "pilot")
        self.assertEqual(self.state("pilot")["rung"], "bundle")

    def test_restarted_server_ends_the_step(self):
        self.to_misses()
        write(self.here / "restarted", "")
        self.ok("next", "pilot")
        self.assertEqual(self.last("pilot")["result"], "not measured")
        self.assertFalse(self.ran())

    def test_busy_slot_waits(self):
        self.prepare_loop()
        self.model.codes = [edit()]
        self.until("trial", "pilot")
        write(self.here / "busy", "")
        self.fails(3, "next", "pilot")
