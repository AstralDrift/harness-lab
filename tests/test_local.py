"""Offline local climbs. The worker and Harbor are simulated, the decisions and ledger are real."""
import contextlib
import io
import json
import tempfile
import sys
from pathlib import Path
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ab
import climb
import ledger
import test_climb_states as states


class Local(TestCase):
    def test_defaults(self):
        allowed = climb.names(*climb.DEVELOPMENT) - climb.names(*climb.WITHHELD, "vision-check", "smoke")
        a, b = [set(s.split(",")) for s in climb.LOCAL_SPLITS]
        self.assertEqual((len(a), len(b)), (8, 8))
        self.assertTrue(a.isdisjoint(b) and a | b <= allowed)

    def test_local_ignores_saved_hosted_supervisor(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            choice = root / "supervisor.json"
            original = '{"name":"claude","send_evidence":true}'
            choice.write_text(original)
            with mock.patch.multiple(climb, CLIMBS=root, CHOICE=choice), mock.patch.object(climb.isolate, "harden"), \
                    mock.patch.object(climb, "init", wraps=climb.init) as init, contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(climb.main(["init", "fresh", "--local", "--base", "HEAD", "--lab", folder]), 1)
                self.assertIn("not in the dataset", err.getvalue())
                args = init.call_args.args[0]
                self.assertEqual((args.supervisor, args.model, args.effort), ("none", "muse-glimmer-1.5", "xhigh"))
                self.assertEqual((args.tasks, args.second_tasks), climb.LOCAL_SPLITS)
                self.assertEqual(choice.read_text(), original)

    def test_calls(self):
        calls = [dict(function_name="read", arguments=args) for args in ({"a": 2, "b": 1}, {"b": 1, "a": 2}, None, None)]
        calls.append(dict(function_name="other", arguments=calls[0]["arguments"]))
        self.assertEqual(climb.tool_counts(dict(steps=[dict(source=s, tool_calls=calls) for s in ("user", "agent")])), (5, 1))

    def test_missing_pair(self):
        line = dict(verdict="confirm", reason="cheap", lost=0, pairs=7, gaps=1)
        ledger.retention(line, 16)
        self.assertEqual((line["verdict"], line["rule_verdict"]), ("repeat", "confirm"))

    def pilot(self, loss=0, gain=False):
        lab = states.States()
        lab.setUp()
        self.addCleanup(lab.doCleanups)
        ref = dict(patch=None, binary=str(lab.top / "ref"), sha256="a"*64)
        state = dict(step=1, phase="evidence", kind="step", ref=ref, control=ref, accepted=[], history=[], calls=0,
                     repairs=0, gate_repairs=0, round=1, repeat=0, first=None, infra=0, failed=0, rejected=0,
                     since_stack=0, stacks=0, confirms=0, skip_jobs=[], stopped=None)
        lab.restore({states.STATE: json.dumps(state).encode()})
        lab.choice = "cheaper"
        c = lab.open()
        c.conf.update(retain_solves=True, model="muse-glimmer-1.5", effort="xhigh")
        for _ in range(16):
            if c.s["phase"] == "explain":
                return c
            if c.s["phase"] != "decide":
                climb.advance(c)
                continue
            path = c.cand / (climb.experiment_name(c) + ".json")
            if 1 + bool(c.s["first"]) == loss:
                stored = lab.top / "scorecard/filled" / ("ab-" + path.name)
                rows = json.loads(stored.read_text())
                next(r for r in rows if r["arm"] != "ref")["passed"] = 0
                if gain:
                    next(r for r in reversed(rows) if r["arm"] == "ref")["passed"] = 0
                stored.write_text(json.dumps(rows))
            # Kill point after writing the verdict but before saving the climb state.
            climb.judge(c, path, "h", c.s["first"])
            climb.advance(c)
        self.fail("did not finish")

    def test_retains_baseline(self):
        c = self.pilot(1)
        self.assertEqual(c.s["ref"], c.s["control"])
        self.assertEqual([x["verdict"] for x in ledger.read(c.ledger)], ["rejected"])

    def test_second_trial_loss(self):
        c = self.pilot(2)
        self.assertEqual(c.s["ref"], c.s["control"])
        self.assertEqual([x["verdict"] for x in ledger.read(c.ledger)], ["confirm", "rejected"])
        self.assertEqual(ledger.read(c.ledger)[1]["rule_verdict"], "accepted")

    def test_gain_cannot_mask_loss(self):
        c = self.pilot(1, gain=True)
        self.assertEqual(c.s["accepted"], [])

    def test_promote_and_replay(self):
        c = self.pilot()
        self.assertEqual(len(c.s["accepted"]), 1)
        self.assertEqual(len(c.s["history"][0]["measurements"]), 2)
        self.assertEqual(c.s["history"][0]["expected_effect"], "e")
        a, b = ledger.read(c.ledger)
        self.assertEqual((a["verdict"], b["verdict"]), ("confirm", "accepted"))
        b["retain_solves"] = False
        c.ledger.write_text(json.dumps(a) + "\n" + json.dumps(b) + "\n")
        with self.assertRaises(ab.Refused):
            climb.judge(c, c.cand / (b["name"] + ".json"), "h", a["name"])
