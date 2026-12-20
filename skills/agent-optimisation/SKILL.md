---
name: agent-optimisation
description: >
  Hill-climb a coding-agent harness (awl by default) on a local model, toward the Harness
  Leaderboard's score: the macro-average resolve rate over Terminal-Bench 2.1 and DeepSWE v1.1,
  with cost on the other axis. Measures the harness against the other harnesses on the same
  model first, changes one lever at a time, accepts a change only on a paired comparison against
  interleaved controls and a held-out split, and turns every accepted change into a pull request
  with its proof. Use when asked to improve, tune, hill-climb or self-improve an agent harness,
  to find what limits awl's score, or to prepare a leaderboard submission.
  Triggers: harness hill climb, agent optimisation, self-improve awl, beat pi, leaderboard rank.
---

# Agent optimisation (hill-climbing a harness)

You improve how many benchmark tasks a harness solves on one model, and at what token cost, with evidence. This repository's baseline is the scoreboard. Its protocol, proxy and scorer are the only way you measure.

The loop:

1. Measure the harness and the reference harnesses on the same tasks.
2. Compute the ceiling.
3. Change one thing in the harness.
4. Measure it against controls.
5. Keep it or reject it, and write down why.
6. Repeat until three levers in a row land inside noise. Then qualify, and open the pull requests.

References, read when needed:

- `references/methodology.md`: tiers, splits, noise, the accept rule.
- `references/levers.md`: harness levers, ordered by expected payoff, with measured evidence.
- `references/integrity.md`: what counts as cheating on the board, and the checks.
- `references/publishing.md`: the pull-request proof, qualification, the leaderboard manifest.

## Local target

Use ~/Dev/harness-lab with ~/Dev/awl. Keep Muse Glimmer 1.5 INT4 Q4_K at xhigh and 524288 throughout. Use mini-swe-agent and goose as references and Pi as the smoke control. See README.md for the pinned light runner. The three smoke tasks are saturated. Exclude them from held-out evaluation and freeze a wider split before proposing changes. A missing proxy log or a run with no complete response is a setup gap. Never accept a lever from smoke results.

## 0. Before touching anything

- Read `PROTOCOL.md`, `MODELS.md`, `HARNESSES.md` and `prompts/00-operator.md`. Every run in a climb follows them.
- Check the GPU. Read the deploy's `status.json` and `config.json` (`prompts/00-operator.md`). If another session owns the model, stop and ask. One model, one slot, `-n 1`.
- Write down the target: the cell (model, effort, window), the harness repository and its base commit, and the reference harnesses.
- Create the climb folder `climbs/<name>/` (gitignored):
  - `PLAN.md`: a timestamped log of every experiment, with numbers, verdict and reason.
  - `THEORY.md`: the ceiling and the time each tier takes.
  - `split.json`: the tune, confirm and held-out task lists, fixed once.
  - `lessons.jsonl`: one line per verdict.
  - `candidates/<n>/`: the diff, the evidence the proposer saw, the score tables, the verdict.
- Read the harness repository's own log of experiments (awl: `arena/LOG.md`). Never rerun a rejected change without a new reason.

## 1. Baseline and ceiling first

- Run the light stage of the cell (`prompts/04-light.md`) for the reference harnesses and the harness under test, if the cell has no light table yet.
- **Ceiling:** the tasks that at least one harness solved in the cell, on any attempt. A task no harness solves on this model is out of reach for a harness change. Report the harness's score as a share of that union.
- **Cost floor:** for each solved task, the fewest tokens any harness used to solve it (`scripts/score.py --json`, proxy tokens).
- Time each tier on this card and write the numbers into `THEORY.md`. Size the tune and confirm sets so one candidate fits a night.

## 2. Ground rules

1. **One change per candidate.** Branch it from the current best. A candidate that changes two levers is split or rejected.
2. **Control for noise.** One attempt is a smoke result. Confirm with three attempts, and run the control on both sides of the candidate: control, candidate, control.
3. **Same facts as the cell.** Same model, window, effort, proxy and task timeout as the baseline. Never change the cell to make a candidate pass.
4. **Never look at the answers.** Neither you nor the proposer opens `tests/`, `solution/` or an upstream fix. The proposer sees only tune-set evidence (`references/integrity.md`).
5. **The held-out split never reaches the proposer.** It decides acceptance, not ideas.
6. **Verify outputs, not just scores.** Read the trajectory of every new pass and every new failure. A sudden win is usually a broken grader or a leak.
7. **Log everything,** rejected candidates first. Negative results are the most reusable output.
8. **Commit, push and open pull requests only as `references/publishing.md` says.** Never merge.

## 3. The loop

```
light table -> ceiling -> proposer reads tune failures -> one-lever diff -> T0 gates
     ^                                                                        |
     |                                                                 T2 tune, 1 attempt
     |                                                                        |
     |                                              T3 confirm: control, candidate, control, 3 attempts
     |                                                                        |
     +--- lessons.jsonl + levers.md + PLAN.md <--- accept or reject <--- held-out + integrity
```

### Who proposes

awl proposes changes to itself: `awl -p` on the cell's model, in a worktree of the awl repository on branch `climb/<n>`. Its prompt holds:

- the failing and slow tune-set trials: the task instruction, the trajectory, and the verifier's pass or fail (never the tests);
- `lessons.jsonl` and `references/levers.md`;
- the rule: one general change, no task names, no special case for a benchmark.

Reject a diff that names a task, touches `arena/tasks` or test answers, or changes more than one lever.

### Tiers

| Tier | What | Attempts | Passes when |
| --- | --- | --- | --- |
| T0 | awl's own gates: `zig build check`, `zig build lint`, `tests/attribution.sh`, `arena/run.py t0` | - | all pass |
| T1 | `tasks/smoke.txt` | 1 | no task the control solves is lost |
| T2 | tune split | 1 | more tasks solved than the control, or as many with 10% fewer tokens |
| T3 | confirm split, interleaved controls | 3 | the accept rule below |
| T4 | the full cell (`prompts/05-full-cell.md`) | 3 | qualification only |

### Accept rule

Accept a candidate only when all of these hold:

- On the confirm split, `scripts/score.py --ref` says `ahead` against both neighbouring controls. That means the 95% paired bootstrap interval excludes 0.
- Tokens per solved task rise by no more than 10%. Wall clock rises by no more than 10%.
- On the held-out split, the candidate's mean is not lower than the control's.
- T0 passes, and the integrity check is clean.

Repeat a surprising win once before you accept it.

### Lever order

`references/levers.md` ranks the levers. Pick the next one by the gap it targets times its past hit rate. The gap is the ceiling minus the current score on the task family the lever affects.

### Plateau

Declare a plateau after three levers in a row land inside noise. Write a STATUS section in `PLAN.md` with three parts:

- the best score against the baseline and the ceiling;
- what limits further gains, with evidence;
- the remaining levers, ranked by their estimated cost.

## 4. Self-improvement

- After every verdict, append one line to `lessons.jsonl`: lever, hypothesis, numbers, verdict, reason.
- Move measured evidence into `references/levers.md`: hit rate, size of the effect, and the cell it was measured in. The next proposal reads it.
- When a gate or a check of this skill let a bad candidate through, fix the gate first. Add the case to `tests/` when it can be expressed as a test.

## 5. Qualify and publish

See `references/publishing.md`.

- Build the best commit from a clean worktree. Run T4. A/B that build against the climb's best binary to prove they match.
- Optional: one cross-model check on a board model through awl's `TB_UPSTREAM=openrouter`, with a dollar budget. It guards against gains that only help the local model.
- Prepare the leaderboard manifest. Opening the pull request on the Space needs the person's approval.

## 6. Reporting

- Start with a table: score, ceiling, tokens per solved task, wall clock, for the baseline, the best candidate and the reference harnesses. Say the tier and the number of attempts.
- Then cover what produced the gains, why the climb stopped, and the open pull requests.
- Say plainly what was not verified. A local Glimmer gain is evidence, not a board rank.
