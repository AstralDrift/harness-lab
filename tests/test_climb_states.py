"""Every state climb.py can reach, and a kill at every point of every step from it.

The driving code (advance, attempt, trial, decide, next_step, finish), experiment files, ab.decide and the ledger are the real
ones. The parts that need a model, git or Harbor are stood in for by their outcomes. The limits are 2 in place of 3 to 5, which
leaves the same states in smaller numbers. A killed step that is started again must end in the state and the ledger of a step that ran through.
"""
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
from functools import cache
from pathlib import Path
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ab
import climb
import ledger

STATE = "climbs/x/state.json"
SPENT = {"cheaper": 6000, "dearer": 14000}
CHOICES = dict(propose=("done", "reject", "infra"), gate=("done", "reject"), trial=("cheaper", "dearer", "gaps", "infra"))
real = {(m, n): getattr(m, n) for m, n in ((climb, "write_json"), (climb.Climb, "save"), (climb.Climb, "log"), (ledger, "add"))}
real_bootstrap = ab.bootstrap


class Killed(BaseException):
    pass


@cache
def slow(diffs):
    return real_bootstrap(list(diffs))


class States(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)
        for folder in ("jobs", "scorecard/filled"):
            (self.top / folder).mkdir(parents=True)
        self.kill, self.ticks, self.choice = None, 0, None
        patches = [mock.patch.object(m, n, self.watched(f)) for (m, n), f in real.items()]
        patches += [mock.patch.object(climb, "before_promotion", return_value=("a"*64, "b"*64)), mock.patch.object(climb, "run_ab", self.watched(self.run_ab)), mock.patch.object(ab, "report", lambda *a: ""),
                    mock.patch.object(ab, "bootstrap", lambda diffs: slow(tuple(diffs))), mock.patch.object(climb, "say", lambda *a: None),
                    mock.patch.object(climb, "CLIMBS", self.top / "climbs"), mock.patch.multiple(climb, MAX_INFRA=2, MAX_FAILED=2, STACK_EVERY=2),
                    mock.patch.multiple(ledger, PLATEAU=2, lab_commit=lambda: None), mock.patch.object(climb.Climb, "verify", lambda c: None),
                    mock.patch.dict(climb.PHASES, evidence=self.evidence, propose=self.propose, gate=self.gate)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    # The stand-ins

    def tick(self):
        self.ticks += 1
        if self.ticks == self.kill:
            raise Killed

    def watched(self, f):
        def call(*args, **kw):
            self.tick()
            out = f(*args, **kw)
            self.tick()
            return out
        return call

    def evidence(self, c):
        c.s.update(phase="brief", calls=0, repairs=0, gate_repairs=0, round=1, repeat=0, first=None, plan=None, feedback=None)

    def bad(self):
        if self.choice == "reject":
            raise climb.Rejected("no good")
        if self.choice == "infra":
            raise climb.Infra("no proxy")

    def propose(self, c):
        self.bad()
        c.s["phase"] = "gate"

    def gate(self, c):
        self.bad()
        c.cand.mkdir(parents=True, exist_ok=True)
        (c.cand / "awl").write_text(f"build of step {c.s['step']}")
        (c.cand / "candidate.patch").write_text("")
        c.s.update(phase="review", plan=dict(lever="l", hypothesis="h", expected_effect="e", briefs=[]))

    def run_ab(self, c, path):
        """As ab.py: a trial that has run is not run again. The job folders are left out, so the stored rows count."""
        self.bad()
        state = c.lab / f"scorecard/filled/ab-{path.stem}.json"
        if state.exists():
            return
        exp = ab.load(path, c.lab)
        ref = exp["arms"][0]["label"]
        state.write_text(json.dumps([
            dict(t, status="infra" if self.choice == "gaps" else "scored", passed=1, prompt=10000 if t["arm"] == ref else SPENT.get(self.choice, 0), cached=0, tokens=0,
                 window=[0, 1]) for t in ab.plan(exp, "")]))

    # The climb, as files

    def open(self):
        c = climb.Climb.__new__(climb.Climb)
        c.dir = c.home = self.top / "climbs/x"
        c.lab, c.dry, c.ledger, c.values, c.withheld = self.top, False, self.top / "ledger.jsonl", [], climb.diffgate.NEVER
        c.conf = dict(name="x", supervisor={"name": "none"}, model="m", effort="e", first_job=1, tasks=list("abcdef"), second=list("ghijkl"))
        c.s = json.loads((c.dir / "state.json").read_text())
        return c

    def files(self):
        out = {}
        for folder, _, found in os.walk(self.top):
            for name in found:
                if not name.endswith((".md", ".log", ".tmp")):
                    with open(f"{folder}/{name}", "rb") as f:
                        out[f"{folder}/{name}"[len(str(self.top)) + 1:]] = f.read()
        return out

    def restore(self, files):
        have = self.files()
        for name in have.keys() - files.keys():
            (self.top / name).unlink()
        for name, data in files.items():
            if have.get(name) != data:
                (self.top / name).parent.mkdir(parents=True, exist_ok=True)
                (self.top / name).write_bytes(data)

    def go(self, work, choice, kill=None):
        """One command. Returns the files after it, or None when it was killed."""
        self.choice, self.kill, self.ticks = choice, kill, 0
        with contextlib.suppress(climb.Infra, climb.Stopped), contextlib.redirect_stdout(io.StringIO()):
            try:
                work(self.open())
            except Killed:
                return None
        return self.files()

    def through(self, start, work, choice):
        """The files after `work`, which must be the same wherever it was killed and started again."""
        self.restore(start)
        want = self.go(work, choice)
        for kill in range(1, self.ticks + 1):
            self.restore(start)
            self.assertIsNone(self.go(work, choice, kill))
            got = self.files()
            if got != want:  # else the kill came after the last write
                got = self.go(work, choice)
            wrong = [name for name in got.keys() | want.keys() if got.get(name) != want.get(name)]
            self.assertEqual(wrong, [], f"killed at {kill} of {self.ticks}, {choice}, in {start[STATE].decode()}")
            self.kills += 1
        return want

    # What must hold in every state

    def check(self, files):
        s = json.loads(files[STATE])
        lines = [json.loads(x) for x in files.get("ledger.jsonl", b"").splitlines()]
        named = {x["name"]: x for x in lines}
        self.assertEqual(len(named), len(lines), "a trial counted twice")
        second = [x["confirms"] for x in lines if "confirms" in x and x["verdict"] != "repeat"]
        self.assertEqual(len(second), len(set(second)), "two answers for one first success")
        best = s["control"]["sha256"]
        for x in s["accepted"]:
            last = named[x["name"]]
            first = named[last["confirms"]]
            self.assertEqual((first["verdict"], last["verdict"]), ("confirm", "accepted"))
            self.assertEqual({(y["reference"]["sha256"], y["candidate"]["sha256"]) for y in (first, last)}, {(best, x["sha256"])})
            self.assertFalse(set(first["tasks"]) & set(last["tasks"]))
            best = x["sha256"]
        self.assertEqual(s["ref"]["sha256"], best, "the reference is not the last accepted build")
        steps = [x["name"] for x in lines if x["verdict"] == "accepted" and "confirm" not in x["name"]]
        self.assertEqual(steps, [x["name"] for x in s["accepted"]], "an accepted change was lost")
        for x in lines:
            if "-stack" in x["name"] or "-confirm" in x["name"]:
                self.assertEqual(x["reference"]["sha256"], s["control"]["sha256"], "a stack trial is against the control")
                self.assertIn(x["candidate"]["sha256"], [a["sha256"] for a in s["accepted"]])
        jobs = [t["job"].split("-")[2] for name, data in files.items() if "/ab-" in name for t in json.loads(data)]
        self.assertEqual(len(jobs), len(set(jobs)), "two trials share a job number")
        if not s["stopped"] and s["phase"] != "explain":  # that step does the stopping
            self.assertTrue(s["infra"] < 2 and s["failed"] < 2 and s["rejected"] < 2, s)
        return s

    def test_every_state_and_every_kill(self):
        ref = dict(patch=None, binary=str(self.top / "ref"), sha256=hashlib.sha256(b"ref").hexdigest())
        first = dict(step=1, phase="evidence", kind="step", ref=ref, control=ref, accepted=[], history=[], calls=0, repairs=0, gate_repairs=0, round=1, repeat=0,
                     first=None, infra=0, failed=0, rejected=0, since_stack=0, stacks=0, confirms=0, skip_jobs=[], stopped=None)
        todo, seen, self.kills, stops = [({STATE: json.dumps(first, indent=1).encode() + b"\n"}, None)], set(), 0, set()
        resume = lambda c: climb.act(c, mock.Mock(command="resume", reason="go on"))
        while todo:
            files, last = todo.pop(0)
            s = self.check(files)
            key = (s["phase"], s["kind"], s["repeat"], bool(s["first"]), s["infra"], s["failed"], s["rejected"], s["since_stack"], min(len(s["accepted"]), 2), (s["stopped"] or "").split(":")[0],
                   last if s["phase"] == "decide" else None)  # what the trial showed
            if key in seen:
                continue
            seen.add(key)
            if s["stopped"]:
                stops.add(key[-2])
                todo.append((self.through(files, resume, None), None))
                continue
            for choice in CHOICES.get(s["phase"], (None,)):
                after = self.through(files, climb.advance, choice)
                now = json.loads(after[STATE])
                self.assertEqual(now["infra"], s["infra"] + 1 if choice == "infra" else 0)
                if s["phase"] == "decide" and s["kind"] == "stack":
                    self.assertEqual(bool(now["stopped"]), last == "dearer")
                todo.append((after, choice))
            if s["accepted"] and s["phase"] == "evidence":
                self.check(self.through(files, climb.confirm, "cheaper"))
        self.assertEqual({p for p, *_ in seen}, set(climb.PHASES))
        self.assertEqual(stops, {"plateau", "2 candidates in a row did not reach a trial", "2 setup failures in a row, the last in propose",
                                 "2 setup failures in a row, the last in trial", "the accepted stack does not beat the original control"})
        self.assertGreater(len(seen), 500)
        self.assertGreater(self.kills, 7000)


if __name__ == "__main__":
    import unittest
    unittest.main()
