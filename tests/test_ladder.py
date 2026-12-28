import fcntl
import json
import sys
from pathlib import Path
from unittest import TestCase

from climb_lab import ClimbCase, TASKS, SECOND, edit, write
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
    def prepare_loop(self, name="pilot", extra=(), targets=1, wins=1, change=None):
        project = self.here / "before"
        write(project / "src", "before")
        records = self.lab / "climbs/private/misses"
        for task in TASKS[:targets]:
            write(records / task, json.dumps(dict(
                task=task, behavior="Ordering was inconsistent.", decision="Assumed insertion order.",
                known="Only current code was checked.", confidence="high", cause="guess", result_sha256="f"*64)))
        fake_trials.trial(self.here, "past", TASKS[-1])
        opts = dict(misses=[str(records / t) for t in TASKS[:targets]],
                    solved=[str(next(self.here.glob("past/*/result.json")))], min_fixed=1, min_wins=wins, cases=[
                        dict(task=t, split=s, project=str(project), question="Is order required?", was_right=r, answer=a)
                        for t, s in [*((t, "dev") for t in TASKS[:targets]), (TASKS[-2], "once")]
                        for r, a in ((False, "yes"), (True, "yes"), (True, "no"))])
        write(self.here / "config", json.dumps(opts | (change or {})))
        self.init(name, extra)
        self.outcomes(ref=["fail", 9000])

    def init(self, name, extra=(), code=0):
        p = self.climb("init", name, "--local", "--ladder", str(self.here / "config"), "--awl", str(self.awl),
                "--base", "main", "--tasks", ",".join(TASKS), "--second-tasks", ",".join(SECOND), "--repeats", "1", *extra)
        self.assertEqual(p.returncode, code, p.stderr[-2000:])
        return p.stderr

    def to_misses(self, **kw):
        """Up to the third rung, with both decision sets passed."""
        self.prepare_loop(**kw)
        self.model.codes = [edit(), *passing(kw.get("targets", 1)), *passing()]
        self.until("trial", "pilot")
        while self.state("pilot")["rung"] != "misses":
            self.ok("next", "pilot")
        self.assertFalse(self.model.codes)

    def test_all_rungs_and_resume(self):
        self.prepare_loop()
        self.model.codes = [edit(), passing()[0], "import time\ntime.sleep(60)"]
        self.until("trial", "pilot")
        p = self.start("next", "pilot")
        self.wait_for(lambda: not self.model.codes)
        p.kill()
        p.wait()
        self.assertFalse(self.ran())
        self.model.codes = [*passing()[1:], *passing()]
        self.ok("loop", "pilot")
        self.assertFalse(self.model.codes)
        state = self.state("pilot")
        self.assertEqual(state["history"][0]["result"], "fix")
        self.assertEqual(state["ref"]["sha256"], state["accepted"][0]["sha256"])
        self.assertEqual(len(self.ran()), 2 + 2*(len(TASKS)+len(SECOND)))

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

    def test_killed_during_a_trial_goes_on(self):
        self.to_misses()
        self.outcomes(**{"ref": ["fail", 9000], "ref-again": ["fail", 9000]})
        write(self.here / "hold", "")
        p = self.start("next", "pilot")
        self.wait_for(lambda: self.ran())
        p.kill()
        p.wait()
        (self.here / "hold").unlink()  # Harbor ends the trial alone
        self.wait_for(lambda: list((self.lab / "jobs").glob("awl-verify-5*-ref/*/result.json")))
        self.wait_for(lambda: self.climb("next", "pilot").returncode == 0)
        self.assertEqual(self.state("pilot")["rung"], "bundle")
        self.assertEqual([x.split()[0].partition("-ref")[2] for x in self.ran() if "-ref" in x], ["", "-again"])

    def test_kill_and_a_machine_failure_on_one_trial_still_end_in_a_verdict(self):
        """In the bundle rung the ledger checks the number of tries again."""
        self.to_misses()
        self.ok("next", "pilot")
        self.outcomes(**{"ref": ["fail", 9000], "ref-again": ["crash", 0], "ref-again-2": ["fail", 9000]})
        write(self.here / "hold", "")
        before = len(self.ran())
        p = self.start("next", "pilot")
        self.wait_for(lambda: len(self.ran()) > before)
        first = self.ran()[-1].split()[0]
        self.assertTrue(first.endswith("-ref"))
        p.kill()
        p.wait()
        (self.here / "hold").unlink()
        self.wait_for(lambda: list((self.lab / "jobs").glob(first + "/*/result.json")))
        self.wait_for(lambda: self.climb("next", "pilot").returncode == 0)
        self.ok("next", "pilot")  # decide
        self.assertEqual(self.state("pilot")["first"], "climb-pilot-001")

    def test_model_away_for_a_moment_does_not_end_the_night(self):
        self.to_misses()
        write(self.here / "away", "")
        self.fails(1, "next", "pilot")
        self.assertEqual(self.state("pilot")["infra"], 1)  # so loop waits and tries again
        (self.here / "away").unlink()
        self.ok("next", "pilot")

    def test_change_proposed_again_after_its_one_use_set_ends_the_step(self):
        self.to_misses()
        write(self.here / "restarted", "")
        self.ok("next", "pilot")
        self.until("brief", "pilot")
        self.model.codes = [edit(), *passing()]
        self.until("trial", "pilot")
        self.ok("next", "pilot")
        self.ok("next", "pilot")
        self.assertEqual(self.last("pilot")["result"], "not measured")
        self.assertIn("measured before", self.last("pilot")["reason"])
        self.assertIn("one-use", (self.lab / "climbs/pilot/attempts.jsonl").read_text())
        self.assertFalse(self.model.codes)

    def test_pass_that_read_the_tests_is_harm(self):
        self.to_misses()
        self.outcomes(ref=["fail", 9000], c001=["leaky", 5000])
        self.ok("next", "pilot")
        self.assertEqual(self.last("pilot")["result"], "harm")
        self.assertIn("integrity", self.last("pilot")["reason"])

    def test_veto_after_a_measured_gain_is_no_harm(self):
        self.to_misses()
        self.model.reviews = [dict(reject="It hides an error.")]
        self.until("explain", "pilot")
        self.assertEqual((self.last("pilot")["result"], self.state("pilot")["accepted"]), ("blocked by review", []))

    def test_busy_slot_waits_in_every_rung(self):
        self.to_misses()
        with open(self.lab / "jobs/wide10.lock", "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            self.fails(3, "next", "pilot")
        self.ok("next", "pilot")
        self.assertEqual(self.state("pilot")["rung"], "bundle")

    def test_init_refuses_a_plan_that_could_mislead(self):
        self.prepare_loop()
        good = json.loads((self.here / "config").read_text())
        write(self.here / "own words", (self.lab / "climbs/private/misses" / TASKS[0]).read_text())
        other = [dict(x, task=TASKS[1]) if x["split"] == "dev" else x for x in good["cases"]]
        fake_trials.trial(self.here, "same", TASKS[0])
        for i, (change, why) in enumerate((
                (dict(misses=[str(self.here / "own words")]), "misses.py wrote"),
                (dict(cases=other), "misses must be in development"),
                (dict(solved=[str(next(self.here.glob("same/*/result.json")))]), "separate finished solve"),
                (dict(min_wins=2), "unreachable"),
                (dict(min_fixed=2), "unreachable"))):  # one mistake and two controls in each set
            write(self.here / "config", json.dumps(good | change))
            self.assertIn(why, self.init(f"bad{i}", code=1))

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

    def test_server_restarted_between_the_arms(self):
        self.to_misses(targets=2)
        self.outcomes(ref=["restart", 9000])
        self.ok("next", "pilot")
        self.assertEqual((self.last("pilot")["result"], len(self.ran())), ("not measured", 1))

    def test_server_restarted_between_two_decisions_ends_the_step(self):
        self.prepare_loop()
        self.model.codes = [edit(), "import time\ntime.sleep(2)\n" + passing()[0]]
        self.until("trial", "pilot")
        p = self.start("next", "pilot")
        self.wait_for(lambda: not self.model.codes)
        write(self.here / "restarted", "")
        self.assertEqual(p.wait(20), 0)
        self.assertEqual(self.last("pilot")["result"], "not measured")

    def test_busy_slot_waits(self):
        self.prepare_loop()
        self.model.codes = [edit()]
        self.until("trial", "pilot")
        write(self.here / "busy", "")
        self.fails(3, "next", "pilot")
