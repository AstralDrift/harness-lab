#!/usr/bin/env python3
"""Seeded synthetic calibration. No model, benchmark tasks or service calls."""
import argparse
import random
from collections import Counter

from paired_rule import Pair, Plan, decide


def stage(rng, plan, gain):
    stable = plan.batch // 7
    shift = gain * plan.batch / (plan.batch - 2*stable)
    rows = []
    for _ in range(plan.looks):
        for i in range(plan.batch):
            p = 1 if i < stable else 0 if i < 2*stable else .5
            q = p if p in (0, 1) else p + shift
            rows.append(Pair(str(i), int(rng.random() < p), int(rng.random() < q),
                             rng.uniform(.5, 1.5), rng.uniform(.5, 1.5), rng.uniform(250, 770), rng.uniform(250, 770)))
        result = decide(rows, plan)
        if result["verdict"] != "promising":
            return result["verdict"], result["look"]
    raise AssertionError("missing terminal decision")


def simulate(n, seed, plan):
    rng = random.Random(seed)
    print("gain_pp accept_pct reject_pct inconclusive_pct mean_nights two_stage_accept_pct two_stage_reject_pct two_stage_mean_nights")
    for gain in (0, 3, 5, 10, -10):
        counts, final = Counter(), Counter()
        nights = total = 0
        for _ in range(n):
            verdict, used = stage(rng, plan, gain/100)
            counts[verdict] += 1
            nights += used
            total += used
            if verdict == "accepted":
                verdict, used = stage(rng, plan, gain/100)
                total += used
            final[verdict] += 1
        print(gain, *(f"{100*counts[k]/n:.2f}" for k in ("accepted", "rejected", "inconclusive")),
              f"{nights/n:.2f}", *(f"{100*final[k]/n:.2f}" for k in ("accepted", "rejected")), f"{total/n:.2f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=4090)
    parser.add_argument("--looks", type=int, default=3)
    args = parser.parse_args()
    simulate(args.runs, args.seed, Plan(looks=args.looks))
