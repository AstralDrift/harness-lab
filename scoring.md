# Reading paired experiments

Run these offline from the repository root. The input defaults to [the saved ledger](scorecard/experiments.jsonl). Use `--ledger PATH` for another ledger with the same schema.

```bash
python3 scripts/dimensions.py
python3 scripts/dimensions.py --json
```

The report compares each candidate only with its own reference. It preserves the recorded verdict and never writes to the ledger. Each scored pair contributes one observation per arm. A repeated task can therefore contribute more than once. The results differ from a task-weighted leaderboard.

| Measure | Interpretation |
|---|---|
| Capability | Solves divided by scored pairs for each arm. |
| Cost per solve | Total cost of scored pairs, including failures, divided by that arm's solves. Units are thousands of uncached input-token equivalents at the recorded prices. Zero solves makes this undefined. |
| Retention | Fraction of reference successes also solved by the candidate. Check gained and lost pairs even when the totals match. |
| Reliability | Infrastructure gaps count individual trials. The ledger cannot reconstruct retries, the complete attempt denominator or repeated successes per task. All-attempt success and repeat reliability remain unknown. |
| Confidence | The ledger's sign-test p-value compares paired wins and losses. The 95% bootstrap interval applies to the mean cost difference in cost units, not cost per solve. Check whether tasks or pairs were resampled. |

For example, `simple041` solved 19 of 24 pairs in both arms. It retained 18 of the reference's 19 solves, gained one and lost one. Cost per solve fell from 141.58 to 104.01. This suggests a cost improvement on this sample. Equal totals do not establish equivalent capability.

Unknowns are JSON `null`. A missing interval does not imply zero uncertainty. For the original decision rules see [ab.py](scripts/ab.py). For trial-level analysis use [score.py](scripts/score.py) on saved jobs.
