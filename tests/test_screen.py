"""A discovery is never authority to replace the reference."""
import sys
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import paired_rule as rule


class Screen(TestCase):
    def test_impossible_cohorts(self):
        for n in (5, 6):
            with self.assertRaises(ValueError):
                rule.validate_schedule(rule.Plan(batch=n*3), list(range(n))*3)
        rule.validate_schedule(rule.Plan(batch=7), list(range(7)))

    def test_discover_cannot_accept(self):
        plan = rule.Plan(batch=8, mode="discover")
        result = rule.decide([rule.Pair(str(i), 0, 1) for i in range(8)], plan)
        self.assertEqual(result["verdict"], "shortlisted")

    def test_consistency_matters(self):
        self.assertLess(rule.flip_tail([3]*6 + [-1]), rule.flip_tail([1]*6 + [-3]))

    def test_only_second_stage_needs_significance(self):
        rows = [rule.Pair(str(i), 0, int(i < 2)) for i in range(24)]
        plan = rule.Plan(batch=24, mode="bundle")
        self.assertEqual(rule.decide(rows, plan)["verdict"], "confirm")
        self.assertEqual(rule.decide(rows, plan, second=True)["verdict"], "promising")

    def test_standalone_experiment_refuses_impossible_plan(self):
        import ab
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "screen.json"
            arms = [dict(label=a, binary=a, sha256=a*64) for a in "ab"]
            exp = dict(name="test", model="m", effort="e", first_job=1, arms=arms,
                       tasks=list("abcdef")*4, policy=ab.policy(dict(batch=24)))
            path.write_text(json.dumps(exp))
            with self.assertRaisesRegex(ab.Refused, "positive threshold"):
                ab.load(path, path.parent)

    def test_flip_tail_matches_exhaustive_arm_swaps(self):
        from itertools import product
        for deltas in product(range(-2, 3), repeat=4):
            if sum(deltas) > 0:
                scores = [sum(d*s for d, s in zip(deltas, signs)) for signs in product((-1, 1), repeat=4)]
                self.assertEqual(rule.flip_tail(deltas), sum(s >= sum(deltas) for s in scores)/len(scores))

    def test_campaign_stops_at_precommitted_budget(self):
        import random
        from simulate_bundles import campaign
        for looks in (1, 3):
            plan = rule.Plan(batch=24, looks=looks, mode="bundle")
            for select in (True, False):
                for seed in range(40):
                    verdict, pairs = campaign(random.Random(seed), .1, plan, select=select)
                    self.assertIn(verdict, ("no bundle", "accepted", "inconclusive", "rejected"))
                    self.assertLessEqual(pairs, 24*(1+select+looks))
                    self.assertEqual(pairs % 24, 0)

    def test_selection_freezes_first_two_qualifying_changes(self):
        from unittest.mock import patch
        import simulate_bundles as sim
        plan = rule.Plan(batch=24, mode="bundle")
        def samples(rng, tasks, gain):
            return [rule.Pair(str(t), 0, int(gain != 0)) for t in tasks]
        with patch.object(sim, "batch", samples):
            self.assertIsNone(sim.select_bundle(None, [0, 0, .05], plan))
            self.assertAlmostEqual(sim.select_bundle(None, [.04, 0, -.02], plan), .02)
            self.assertAlmostEqual(sim.select_bundle(None, [.04, .04, -.02], plan), .08)
