#!/usr/bin/env python3
"""Read-only comparison of capability, cost, reliability and uncertainty in a saved experiment ledger."""
import argparse
import json
import math
from pathlib import Path

DEFAULT = Path(__file__).resolve().parents[1] / "scorecard/experiments.jsonl"


def ratio(numerator, denominator):
    return round(numerator / denominator, 4) if denominator else None


def summarize(row):
    """All denominators are scored pairs. Gaps count individual trials, so they cannot reconstruct planned pairs."""
    a, b = (row[k]["label"] for k in ("reference", "candidate"))
    n, won, lost = row["pairs"], row["won"], row["lost"]
    left, right = row["solves"][a], row["solves"][b]
    retained = left - lost
    if (a == b or any(type(i) is not int or i < 0 for i in (n, won, lost, left, right))
            or retained < 0 or retained + won != right or left + won > n):
        raise ValueError("inconsistent paired counts")

    def arm(label, solves):
        cost = row["cost"][label]
        if not math.isfinite(cost) or cost < 0:
            raise ValueError("invalid paired cost")
        return dict(label=label, solves=solves, solve_rate=ratio(solves, n),
                    cost=cost, cost_per_solve=ratio(cost, solves))

    return dict(name=row["name"], model=row["model"], effort=row["effort"], price=row["price"],
                verdict=row["verdict"], tasks=len(row["tasks"]), pairs=n,
                reference=arm(a, left), candidate=arm(b, right),
                gained=won, lost=lost, retained=retained, retention=ratio(retained, left),
                infra_trials=row.get("gaps"), all_attempt_success=None, repeat_reliability=None,
                solve_sign_p=row.get("p"), cost_delta_ci95=row.get("cost_ci"), ci_over=row.get("ci_over"))


def display(x):
    return "unknown" if x is None else str(x)


def report(rows):
    print("Scored pairs only. Cost in thousands of uncached input-token equivalents.")
    print("All-attempt success and repeat reliability: unknown from ledger aggregates.")
    for r in rows:
        print(f"\n{r['name']} | {r['model']} {r['effort']} | {r['tasks']} tasks | "
              f"{r['pairs']} pairs | infra trials {display(r['infra_trials'])} | recorded verdict {r['verdict']}")
        for side in ("reference", "candidate"):
            arm = r[side]
            print(f"  {side} {arm['label']}: solved {arm['solves']}/{r['pairs']}, "
                  f"cost {arm['cost']}, cost/solve {display(arm['cost_per_solve'])}")
        print(f"  gained {r['gained']}, lost {r['lost']}, retained {r['retained']} of "
              f"{r['reference']['solves']} reference solves, sign p {display(r['solve_sign_p'])}")
        ci = r["cost_delta_ci95"]
        print("  mean cost delta (candidate minus reference), 95% interval: " +
              (f"{ci[0]} [{ci[1]}, {ci[2]}] over {r['ci_over']}" if ci else "unknown"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger", type=Path, default=DEFAULT)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    rows = []
    line = 0
    try:
        with args.ledger.open(encoding="utf-8") as source:
            for line, text in enumerate(source, 1):
                rows.append(summarize(json.loads(text)))
        if not rows:
            raise ValueError("empty ledger")
        if args.json:
            print(json.dumps(rows, indent=2, allow_nan=False))
        else:
            report(rows)
    except (OSError, ValueError, TypeError, KeyError, IndexError) as error:
        parser.error(f"{args.ledger}:{line}: {error}")


if __name__ == "__main__":
    main()
