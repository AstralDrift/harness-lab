"""Pure solves-first decision at a preregistered batch boundary."""
import math
from collections import defaultdict
from dataclasses import dataclass

VERSION = "solves-v2"


@dataclass(frozen=True)
class Plan:
    batch: int = 28
    mode: str = "replicate"
    screen_net: int = 1
    looks: int = 3
    retries: int = 1
    alpha: float = .05
    min_tasks: int = 5
    min_gain: float = .02
    saving: float = .05
    warning_ratio: float = 2.0
    time_weight: float = .25

    def __post_init__(self):
        if self.mode not in ("replicate", "discover", "bundle"):
            raise ValueError("invalid mode")
        for name, lo, hi in (("screen_net", 1, self.batch), ("batch", 2, 10000), ("looks", 1, 30), ("retries", 0, 5), ("min_tasks", 2, self.batch)):
            n = getattr(self, name)
            if type(n) is not int or not lo <= n <= hi:
                raise ValueError(f"invalid {name}")
        for name in ("alpha", "min_gain", "saving", "warning_ratio", "time_weight"):
            x = getattr(self, name)
            if type(x) not in (float, int) or not math.isfinite(x):
                raise ValueError(f"invalid {name}")
        if not (0 < self.alpha <= .25 and 0 < self.min_gain <= 1 and 0 < self.saving <= 1
                and self.warning_ratio > 1 and 0 <= self.time_weight <= 1):
            raise ValueError("invalid thresholds")


@dataclass(frozen=True)
class Pair:
    task: str
    old: int | None
    new: int | None
    old_cost: float = 0
    new_cost: float = 0
    old_time: float = 0
    new_time: float = 0


def tail(positive, negative):
    """One-sided exact sign tail under exchangeable arm labels, one vote per task."""
    n = positive + negative
    if positive <= negative:
        return 1.0
    return sum(math.comb(n, i) for i in range(negative + 1)) / 2**n


def score(rows, weight):
    """Paired fractional savings on joint solves. Positive favors the candidate."""
    old = sum(r.old_cost for r in rows)
    new = sum(r.new_cost for r in rows)
    a = sum(r.old_time for r in rows)
    b = sum(r.new_time for r in rows)
    # Symmetric normalization preserves the sign-flip null under arm swaps.
    return (1-weight) * (old-new) / (max(old, new) or 1) + weight * (a-b) / (max(a, b) or 1)


def validate_schedule(plan, schedule, *, second=False):
    n = len(set(schedule))
    if len(schedule) != plan.batch or n < plan.min_tasks:
        raise ValueError("too few distinct tasks or wrong batch")
    screen = plan.mode == "discover" or (plan.mode == "bundle" and not second)
    if not screen and 2.0**-n > plan.alpha / plan.looks / (2 if plan.mode == "replicate" else 1):
        raise ValueError("too few distinct tasks to reach the positive threshold even with perfect wins")


def flip_tail(deltas):
    """One independent arm swap per task. Count subsets with loss mass <= observed."""
    if sum(deltas) <= 0:
        return 1.0
    weights = [abs(d) for d in deltas if d]
    limit = sum(-d for d in deltas if d < 0)
    if len(weights)*(limit+1) > 2_000_000:
        # Conservative upper bound for unusually large schedules.
        return math.exp(-sum(deltas)**2 / (2*sum(d*d for d in weights)))
    counts = [1] + [0]*limit
    for w in weights:
        for i in range(limit, w-1, -1):
            counts[i] += counts[i-w]
    return sum(counts) / 2**len(weights)


def decide(rows, plan, *, second=False):
    """rows includes every scheduled pair so far, including gaps after bounded retries."""
    look, remainder = divmod(len(rows), plan.batch)
    if remainder or not 1 <= look <= plan.looks:
        raise ValueError("not a registered look")
    tasks = defaultdict(list)
    done = []
    for r in rows:
        if not r.task or r.old not in (0, 1, None) or r.new not in (0, 1, None):
            raise ValueError("invalid pair")
        if r.old is None or r.new is None:
            continue
        if any(x < 0 or not math.isfinite(x) for x in (r.old_cost, r.new_cost, r.old_time, r.new_time)):
            raise ValueError("invalid cost or time")
        done.append(r)
        tasks[r.task].append(r)
    diffs = [sum(r.new-r.old for r in group)/len(group) for group in tasks.values()]
    delta = sum(diffs)/(len(diffs) or 1)
    wins, losses = sum(x > 0 for x in diffs), sum(x < 0 for x in diffs)
    cost = [sum(r.old_cost for r in done), sum(r.new_cost for r in done)]
    seconds = [sum(r.old_time for r in done), sum(r.new_time for r in done)]
    warnings = [name for name, (a, b) in (("cost", cost), ("time", seconds)) if b > plan.warning_ratio*a]
    out = dict(rule=VERSION, look=look, pairs=len(done), gaps=len(rows)-len(done), won=sum(r.new > r.old for r in done),
               lost=sum(r.new < r.old for r in done), retained=sum(r.new and r.old for r in done), task_delta=delta,
               cost=cost, seconds=seconds, warnings=warnings, gain_p=tail(wins, losses), harm_p=tail(losses, wins))

    if plan.mode != "replicate":
        totals = [sum(int(r.new)-int(r.old) for r in group) for group in tasks.values()]
        out.update(rule="solves-v3", gain_p=flip_tail(totals), harm_p=flip_tail([-d for d in totals]))

    def result(verdict, reason):
        return dict(out, verdict=verdict, reason=reason)

    # Each directional endpoint has its own look-adjusted cutoff. Include the efficiency
    # endpoint in the positive family if it can be tested on this schedule.
    cutoff = plan.alpha / plan.looks
    enough = len(tasks) >= plan.min_tasks and not out["gaps"]
    if plan.mode != "replicate":
        if not enough:
            return result("inconclusive", "incomplete evidence")
        if delta <= -plan.min_gain and out["harm_p"] <= cutoff:
            return result("rejected", "fewer solves")
        if plan.mode == "discover" or not second:
            if look != 1:
                raise ValueError("screening has exactly one look")
            if out["won"] - out["lost"] >= plan.screen_net and delta >= plan.min_gain:
                return result("shortlisted" if plan.mode == "discover" else "confirm", "development screen only")
            return result("inconclusive", "screen did not show a useful gain")
        if delta >= plan.min_gain and out["won"] > out["lost"] and out["gain_p"] <= cutoff:
            return result("accepted", "more solves on the frozen second stage")
        return result("promising", "more evidence needed") if look < plan.looks else result("inconclusive", "look budget exhausted")
    if enough and delta >= plan.min_gain and out["won"] > out["lost"] and out["gain_p"] <= cutoff/2:
        return result("accepted", "more solves")
    if enough and delta <= -plan.min_gain and out["lost"] > out["won"] and out["harm_p"] <= cutoff:
        return result("rejected", "fewer solves")
    if enough and not wins and not losses:
        shared = [[r for r in group if r.old and r.new] for group in tasks.values()]
        savings = [score(group, plan.time_weight) for group in shared if group]
        p = tail(sum(x > 0 for x in savings), sum(x < 0 for x in savings))
        if (len(savings) >= plan.min_tasks and p <= cutoff/2 and sum(savings)/len(savings) >= plan.saving
                and score(done, plan.time_weight) >= plan.saving):
            return result("accepted", "observed ties and lower resource use")
    if look < plan.looks and not out["gaps"]:
        return result("promising", "more evidence needed")
    return result("inconclusive", "incomplete pairs" if out["gaps"] else "look budget exhausted")
