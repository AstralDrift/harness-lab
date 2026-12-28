"""One fixed campaign. Synthetic independent outcomes only, no model or dataset access."""
import argparse
import random
from collections import Counter

from paired_rule import Pair, Plan, decide


def batch(rng, tasks, gain):
    # Each consecutive block of eight includes one always, one never, six variable.
    rows = []
    for task in tasks:
        if task % 8 < 2:
            old = new = int(task % 8 == 0)
        else:
            old = int(rng.random() < .5)
            new = int(rng.random() < .5 + gain * 4/3)
        rows.append(Pair(str(task), old, new))
    return rows


def campaign(rng, gain, plan, *, select=True):
    used = 0
    if select:
        # Three complementary changes on disjoint slices of A. Each has half the
        # bundle effect. Freeze two qualifying changes, never search over bundles.
        screen = Plan(batch=8, mode="discover", screen_net=plan.screen_net)
        positive = []
        for start in (0, 8, 16):
            result = decide(batch(rng, range(start, start+8), gain/2), screen)
            if result["verdict"] == "shortlisted":
                positive.append(start)
        used = 24
        if len(positive) < 2:
            return "no bundle", used
    result = decide(batch(rng, range(24), gain), plan)
    used += 24
    if result["verdict"] != "confirm":
        return result["verdict"], used
    rows = []
    for _ in range(plan.looks):
        rows.extend(batch(rng, range(24, 48), gain))
        used += 24
        verdict = decide(rows, plan, second=True)["verdict"]
        if verdict != "promising":
            return verdict, used
    raise AssertionError("unterminated confirmation")


def simulate(runs, seed, looks, net):
    plan = Plan(batch=24, looks=looks, mode="bundle", screen_net=net)
    print("selection gain_pp no_bundle_pct reached_B_pct accept_pct reject_pct inconclusive_pct mean_hours accepts_per_100h")
    for select in (False, True):
        for pp in (0, 3, 5, 10, -10):
            rng = random.Random(seed)
            counts = Counter()
            pairs = reached = 0
            for _ in range(runs):
                verdict, used = campaign(rng, pp/100, plan, select=select)
                counts[verdict] += 1
                pairs += used
                reached += used > (48 if select else 24)
            hours = pairs * 17 / 60
            values = (counts["no bundle"], reached, counts["accepted"], counts["rejected"], counts["inconclusive"])
            print("three" if select else "fixed", pp, *(f"{100*n/runs:.3f}" for n in values),
                  f"{hours/runs:.2f}", f"{100*counts['accepted']/hours:.3f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=20000)
    parser.add_argument("--seed", type=int, default=4090)
    parser.add_argument("--looks", type=int, default=3)
    parser.add_argument("--net", type=int, default=1)
    simulate(**vars(parser.parse_args()))
