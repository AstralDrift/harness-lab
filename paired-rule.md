# Solves first, v2

This PR supplies a pure decision function. The runner must freeze the plan, arm identities and ordered task list before sampling. Each stage takes at most batch × looks scheduled pairs (default 28 × 3). At most retries extra attempts per arm per pair (default one) are reserved for technical failures only. The worst case is 336 attempts per stage. A missing verdict is a gap and ends that stage inconclusively. Never replace a scored failure with a retry. Persist every batch, decide once per full batch on all pairs so far, and stop at the first terminal verdict.

Each task gets one sign from its mean paired solve difference, regardless of repeats. The rule requires agreement between direction of net pairs and equal-task mean, a minimum absolute gain and enough distinct tasks. Under independent tasks and exchangeable arm labels within task under the null, the one-sided sign tail is exact in the favored direction. Bonferroni splits alpha over planned looks and splits positive evidence between solves and efficiency. Harm has its own directional budget. This is a screen under those assumptions, not a guarantee against temporal drift, correlated tasks or selection across many candidates.

Only exact per-task observed solve ties unlock resource comparisons. The weighted mean of symmetric fractional cost and elapsed-time savings on joint solves must clear the saving threshold, with directional support across tasks and savings over all pairs too. Observed ties do not prove equivalence. A large cost or time ratio triggers a warning only. The default settings in Plan are provisional. Promising means continue sampling, including early ties. A terminal inconclusive result is eligible for future investigation but cannot be extended past this plan. Only evidence of harm rejects. No futility boundary is assumed.

## Synthetic calibration

Run `python3 scripts/simulate_rule.py` with Python 3.12. Seed 4090, 2,000 independent simulations per effect. Each night repeats 28 tasks, four always solved, four never solved and twenty with independent 50% control success. Shift the latter to achieve the stated overall gain. Costs and times vary independently with identical distributions across arms. A second stage uses an independent set with the same mix only after first-stage success. A night assumes 28 pairs and no gaps or retries. These are illustrative distributions, not observed server rates.

| True gain (pp) | Accept % | Reject % | Inconclusive % | Mean nights | Two-stage accept % | Two-stage reject % | Mean total nights |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 1.10 | 1.75 | 97.15 | 2.97 | 0.00 | 1.75 | 3.01 |
| +3 | 2.85 | 0.45 | 96.70 | 2.97 | 0.10 | 0.45 | 3.05 |
| +5 | 3.85 | 0.35 | 95.80 | 2.96 | 0.05 | 0.35 | 3.07 |
| +10 | 13.40 | 0.05 | 86.55 | 2.89 | 2.05 | 0.05 | 3.28 |
| −10 | 0.00 | 20.25 | 79.75 | 2.81 | 0.00 | 20.25 | 2.81 |

Null acceptance is a false accept. Rejection under positive gains is a false reject. Failure to detect a gain includes inconclusive results too. Zero observed events in 2,000 runs still permits risk around 0.15% at a one-sided 95% bound. Do not rank 0.05% against 0.10% on one or two events.

**Three nights cannot reliably detect +3 pp.** Even an optimistic single-look normal approximation with independent pairs, 0.357 disagreement, one-sided 5% and 80% power gives about 2,450 pairs or 88 nights. This approximation is for net pair differences, not a power guarantee for the task sign rule. Two positive screens are particularly expensive. Use individual short screens to find material regressions. For subtle gains, preselect complementary inconclusive changes by mechanism, freeze one combined patch, run deterministic checks and compare the bundle against its unchanged control on fresh paired development tasks. Reserve an independent cohort for replication. Report only a bundle effect. Avoid repeatedly selecting subsets against the same outcomes.

The paired wins, losses, retained solves and exclusion of gaps follow the reporting conventions of PR #24. This work starts on main and imports no branch code.
