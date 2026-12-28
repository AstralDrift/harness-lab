# Finding changes on a single GPU

Use a fresh local climb. The default `--mode replicate` preserves [solves-v2](paired-rule.md) and its two significance tests. Choose a mode explicitly for solves-v3. The original paired simulator still runs unchanged.

## One discovery

Choose private, disjoint development lists before collecting evidence. For example, from 48 eligible DeepSWE tasks, reserve 24 as B and use the other 24 as A. Keep related repositories together and balance languages where feasible. Do not select by previous failures. No split is installed. Avoid using a task as B if it has already informed the work.

For one change, supply an eight-task slice of A and the full B list. Set the shell variables to your own checkout, pinned commit and private file locations. The following commands initialize and inspect a new climb. They do not start trials.

```bash
python3 scripts/climb.py init screen01 --local --mode discover --dataset deepswe \
  --awl "$AWL_REPO" --base "$BASE" --tasks "$SLICE" --second-tasks "$B" --repeats 1
python3 scripts/climb.py status screen01
```

When a live step is authorized, use the usual loop with one step. Discovery runs one paired batch against the reference. B is reserved and never run. A shortlist requires a net gain of at least one pair and an equal-task gain of at least two percentage points by default. Change `screen_net` and `min_gain` through the policy file at init. A shortlist cannot promote, publish, or count as a first confirmation. A technical gap is inconclusive. The loop may generate more proposals against the unchanged reference.

## One frozen bundle

Review complementary patches and their tests, then assemble one patch against the same base outside the climb. Generate a canonical diff from a clean, isolated AWL worktree with only the intended edits staged. Use `git diff --cached --no-ext-diff --no-color "$BASE"`. Existing scope, safety, size, text-file and diff checks still apply. The operator chooses the bundle. The runner never searches combinations against B.

```bash
python3 scripts/climb.py init bundle01 --local --mode bundle --dataset deepswe \
  --awl "$AWL_REPO" --base "$BASE" --tasks "$A" --second-tasks "$B" --repeats 1 \
  --bundle-patch "$PATCH" --bundle-hypothesis "$HYPOTHESIS"
python3 scripts/climb.py status bundle01
```

Use one step per frozen climb. The lab checks that the canonical patch matches the hash fixed at initialization. No model writes or repairs the bundle. Fresh pairs on all of A decide whether to spend B. The ledger's first `confirm` is only permission to evaluate the frozen bundle on B. Never pool A and B. Only B can earn `accepted`, and promotion still requires independent review and rebuild. A reused B is development data because the promotion outcome feeds back. There is no claim about unseen tasks.

## Statistics and stopping

At each look, sum the paired solve differences within each task. Swap each task's two arms as a unit. The one-sided tail counts assignments with at least the observed net gain. This preserves magnitude without treating repeated runs of one task as independent tasks. It assumes exchangeable arms and independent task clusters under the null. Correlated repositories, time trends and repeated campaigns can violate these assumptions. The implementation uses a conservative exponential upper bound for unusually large tables.

Only solves can promote a bundle. Cost and time remain reported. B uses the precommitted one-sided alpha divided by planned looks, with a separate directional test for harm. At defaults, three looks require at least six distinct B tasks even under perfect wins. The original replicate mode requires seven because it also tests efficiency. Repeats cannot rescue an unreachable schedule. A non-significant last look remains inconclusive.

## Synthetic campaigns

Run the following from the lab root. Python standard library only.

```bash
python3 scripts/simulate_bundles.py
python3 scripts/simulate_bundles.py --looks 1
python3 scripts/simulate_bundles.py --mixed
```

Seed 4090, 20,000 campaigns per scenario. In every eight tasks one always succeeds, one always fails and six have independent 50% baseline success. Gains shift the variable tasks. Model time is assumed to be 8.5 minutes per arm. One 24-pair batch costs 6 h 48 min. Three looks on B plus A cost at most 27 h 12 min. Adding three eight-pair discovery screens raises the maximum to 34 h, or five 24-pair nights. These are trial times only. Builds, inference for writing and reviewing patches, retries, interruptions and technical gaps are excluded.

The fixed campaign starts with a known patch. The selection campaign tests three changes with identical half-effects on disjoint slices of A and takes the first two shortlisted in predetermined order. Fewer than two ends the campaign. Effects add without interaction. Percentages use **all campaigns**, including those ending before B. Null acceptance is false acceptance. Rejection under positive effects is false rejection. Neither includes missed gains classified as inconclusive or no bundle.

| True gain | Fixed accepted | Fixed rejected | Fixed inconclusive | Selection accepted | Selection rejected | No bundle |
|---|---:|---:|---:|---:|---:|---:|
| 0 pp | 0.855% | 1.530% | 97.615% | 0.290% | 0.535% | 66.745% |
| +3 pp | 2.290% | 0.850% | 96.860% | 0.825% | 0.345% | 62.450% |
| +5 pp | 4.065% | 0.530% | 95.405% | 1.580% | 0.240% | 59.545% |
| +10 pp | 14.355% | 0.120% | 85.525% | 6.555% | 0.080% | 52.425% |
| −10 pp | 0.010% | 7.260% | 92.730% | 0.000% | 1.540% | 78.090% |

At +10 pp, a fixed bundle with three looks averaged 21.11 trial hours and 0.680 accepts per 100 hours. One look averaged 11.84 hours and 0.696 accepts per 100 hours, with 8.240% acceptance and 0.950% null acceptance. These small throughput differences do not establish a winner. The fixed campaign assumes a bundle is already available for free. Selection at +10 pp averaged 16.82 hours and 0.390 accepts per 100 hours with three looks.

The mixed scenario shuffles one +5 pp, one neutral and one −5 pp candidate. Among 20,000 campaigns, 13,251 formed no bundle. Of 155 statistical acceptances, 138 improved, 16 were neutral and one harmed. These are simulated effects before reviewer veto. The mixed campaign averaged 12.22 hours. This ratio depends on the assumed pool, with no estimate of real reviewer accuracy.

**Interpretation.** Power remains low, especially for +3 pp. Explicit detection of harm is also weak. Treat a shortlist as a lead. Use deterministic regression tests and review for safety. Keep the reference until both the promotion measurement and review clear. Do not repeatedly spend B to optimize a bundle.
