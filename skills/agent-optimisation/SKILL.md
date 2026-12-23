---
name: agent-optimisation
description: >
  Hill-climb a coding-agent harness (awl by default) on a local model, toward the Harness
  Leaderboard's score: the macro-average resolve rate over Terminal-Bench 2.1 and DeepSWE v1.1,
  with cost on the other axis. Sets targets from the public board and the other harnesses on the
  same model, changes one lever at a time, accepts a change on lower paired token cost, shown twice on
  different tasks, with solves as a guardrail, keeps a ledger, and turns every accepted change into a pull request
  with its proof. Use when asked to improve, tune, hill-climb or self-improve an agent harness,
  to find what limits awl's score, or to prepare a leaderboard submission.
  Triggers: harness hill climb, agent optimisation, self-improve awl, beat pi, leaderboard rank.
---

# Agent optimisation (hill-climbing a harness)

You improve how many benchmark tasks a harness solves on one model, and at what token cost, with evidence. This repository's baseline is the scoreboard. Its protocol, proxy and scorer are the only way you measure.

The loop:

1. Measure the harness and the reference harnesses on the same tasks.
2. Read the targets and the ceiling (`scripts/board.py`).
3. Change one thing in the harness.
4. Measure it against controls.
5. Keep it or reject it, and write down why (`scripts/ledger.py`).
6. Repeat until three levers in a row are rejected. Then qualify, and open the pull requests.

References, read when needed:

- `references/methodology.md`: tiers, splits, noise, the accept rule.
- `references/levers.md`: harness levers, ordered by expected payoff, with measured evidence.
- `references/integrity.md`: what counts as cheating on the board, and the checks.
- `references/publishing.md`: the pull-request proof, qualification, the leaderboard manifest.

## Local target

Use ~/Dev/harness-lab with ~/Dev/awl. Keep Muse Glimmer 1.5 INT4 Q4_K at xhigh and 524288 throughout. Do not run Qwen4 or Inkling here: their public results are the bar, not a cell to repeat. Use Oppi and goose as references and Pi as the smoke control. The goal is first place at 100/0, 50/50 and 0/100. See README.md for the runners and task lists. The three smoke tasks are saturated. A missing proxy log or a run with no complete response is a setup gap. Never accept a lever from smoke results.

## 0. Before touching anything

- Read `PROTOCOL.md`, `MODELS.md`, `HARNESSES.md` and `prompts/00-operator.md`. Every run in a climb follows them.
- Check the GPU. Read the deploy's `status.json` and `config.json` (`prompts/00-operator.md`). If another session owns the model, stop and ask. One model, one slot, `-n 1`.
- Write down the target: the cell (model, effort, window), the harness repository and its base commit, and the reference harnesses.
- Create the climb folder `climbs/<name>/` (gitignored):
  - `PLAN.md`: a timestamped log of every experiment, with numbers, verdict and reason.
  - `THEORY.md`: the ceiling and the time each tier takes.
  - `candidates/<n>/`: the diff, the evidence the proposer saw, the experiment file, the report.
  `climb.py init` creates it, without `THEORY.md`.
- Read the ledger (`scripts/ledger.py show`). It is the record of verdicts. The task lists are in `tasks/` and are frozen.
- Read the harness repository's own log of experiments (awl: `arena/LOG.md`). Never rerun a rejected change without a new reason.

## 1. Baseline and ceiling first

- Run the light stage of the cell (`prompts/04-light.md`) for the reference harnesses and the harness under test, if the cell has no light table yet.
- **Ceiling:** the tasks that at least one harness solved on any attempt. `scripts/board.py` prints it for the public models. On Glimmer it is the union over the local jobs, and a lower bound while few harnesses have run.
- **Targets:** the ladder in `scripts/board.py`. Name the highest rung cleared and the next one. Another model's rung is a bar, not proof about the harness.
- **Cost floor:** for each solved task, the fewest tokens any harness used to solve it (`scripts/score.py --json`, proxy tokens).
- Time each tier on this card and write the numbers into `THEORY.md`.

## 2. Ground rules

1. **One change per candidate.** Branch it from the current best. A candidate that changes two levers is split or rejected.
2. **Control for noise.** Run pairs with `scripts/ab.py`: the same task, one trial per arm, the lead alternating. Fix the tasks and the number of pairs before the first trial.
3. **Same facts as the cell.** Same model, window, effort, proxy and task timeout as the baseline. Never change the cell to make a candidate pass.
4. **Never look at the answers.** Neither you nor the proposer opens `tests/`, `solution/` or an upstream fix. The proposer sees only development-task evidence (`references/integrity.md`).
5. **The held-out split never reaches the proposer.** It decides acceptance, not ideas.
6. **Verify outputs, not just scores.** Read the trajectory of every new pass and every new failure. A sudden win is usually a broken grader or a leak.
7. **Log everything,** rejected candidates first. Negative results are the most reusable output.
8. **Commit, push and open pull requests only as `references/publishing.md` says.** Never merge.

## 3. The loop

```
targets + ceiling -> read development failures -> one-lever diff -> T0 gates
     ^                                                                |
     |                                               T2 paired trials, development lists
     |                                                                |
     +--- ledger + levers.md <--- confirm, repeat or reject <-- integrity check
                                    |
                 second trial on other tasks -> accept or reject
```

### Run it with climb.py

`scripts/climb.py` does steps 3 to 6. A supervisor picks the lever and reviews. The local model in awl writes the change. The scripts judge. Commands, from the harness-lab folder:

1. `python3 scripts/climb.py status NAME` says what comes next.
2. `python3 scripts/climb.py next NAME` does it.
3. If it says "waiting for the supervisor", follow `prompts/climb.md`.
4. Repeat. Exit code 3 means the model slot is busy: wait. Exit code 5 means the climb stopped: read `climbs/NAME/PLAN.md`.

`python3 scripts/climb.py loop NAME --steps 1 --hours 6` does all of it unattended. Setup is in `README.md`, "Self-improvement loop".

If you are the worker: `/work/evidence/README.md` lists what you have. Make one general change in `/work/awl`, then stop. No task names, no special case for a benchmark, no weaker test. You cannot build there; the gate does.

### Tiers

| Tier | What | Passes when |
| --- | --- | --- |
| T0 | `climb.py gate`: the diff rules, then awl's build, unit tests, lint and check. By hand before a pull request: `tests/e2e.sh`, `arena/run.py t0` | all pass |
| T1 | `tasks/smoke.txt`, one attempt | no task the control solves is lost |
| T2 | `scripts/ab.py` pairs on development tasks, 5 or more tasks and 6 or more pairs | the accept rule: `confirm` |
| T2b | the same two builds on 5 or more other tasks, 6 or more pairs | the accept rule again: `accepted` |
| T3 | `scripts/ab.py` pairs on all of `tasks/confirm.txt`, 3 or more per task | only for a claim of a higher solve rate |
| T4 | `tasks/heldout.txt`, then the full cell (`prompts/05-full-cell.md`) | qualification only |

### Accept rule

Small samples can show a cost change. They cannot show a small change in solve rate. So cost decides and solves are a guardrail. `ab.decide` applies this to the complete pairs of one trial, in order:

1. Fewer than 6 pairs: repeat.
2. The candidate lost 2 or more pairs more than it won: reject, whatever it saved.
3. On the whole confirm list, a sign test under 0.05, a task-level interval above 0 and at most 10% more cost: accept, and the higher solve rate may be claimed.
4. The 95% interval of the cost difference reaches 0: reject. The interval resamples tasks, or pairs when there are fewer than 5 tasks.
5. No pair solved by both arms: reject. Giving up sooner is no saving, so a trial in which nothing was solved shows none.
   Dearer on the pairs the reference solved: reject. The saving came from failing early. Here a pair that the candidate
   failed counts if it was dearer, and never as a saving. So one more solve can never turn an acceptance into a rejection.
6. Fewer than 5 tasks: repeat on more tasks. Otherwise accept as a cost win, with no claim about solves.

**One success is not enough.** simple041 looked 27% cheaper over 24 pairs and was rejected on 13 other tasks. So `ledger.py add` records a first success as `confirm`. The change counts as accepted only after a second trial that passes the same rule on tasks the first did not use: `ledger.py add second.json --confirms FIRST --hypothesis "..."`. The ledger refuses a shared task, another build, setting or price, and another try once the second trial has an answer. `--verdict` can only make a verdict stricter. Lines from before 2026-12-23 stay as they are.

T0 and the integrity check must also pass, in both trials. Know what the guardrail misses. In a simulation of 24 independent pairs at an 80% solve rate it rejects 29% of harmless changes, 62% of those that lose 10 points and 86% of those that lose 20. Three attempts on the confirm list detect a gain of 20 points about a third of the time and 30 points about 70%. Several accepted changes can therefore hide a loss: compare the stack with the original control before a release.

"Repeat" means a new experiment name with fresh pairs, planned in advance. Record both.

### Lever order

`references/levers.md` ranks the levers. Pick the next one by the gap it targets times its past hit rate. The gap is the ceiling minus the current score on the task family the lever affects.

### Plateau

`scripts/ledger.py show` counts rejected changes since the last accepted one. A `confirm` neither counts nor resets, and stays listed until its second trial has an answer. Three in a row is a plateau. Write a STATUS section in `PLAN.md` with three parts:

- the best score against the baseline and the ceiling;
- what limits further gains, with evidence;
- the remaining levers, ranked by their estimated cost.

### Gotchas, each met in this lab

- **A grader that never ran looks like a miss.** Its own download can fail, and the reward stays 0. It happened in 2 of 560 trials. `score.py` and `ab.py` list these as gaps, not misses.
- **Mixed CPU policies are not comparable.** Older jobs ran under the task's CPU limit, newer ones on the whole host. `HLAB_CPU` sets it. Never pair one with the other.
- **A server can end with the harness.** Some tasks need a process that still runs when the grader starts. If awl stops its background commands at exit, a correct solution fails. Look for this before blaming the model.
- **Cached context is the main cost.** Over 259 saved awl trials it was 75% of the cost, output 17% and uncached input 8%. Each request sends the whole conversation again, so what matters is the number of turns and how long the conversation gets. Keeping 12 KB of a long output, not 20 KB, saved nothing measurable (outcap041).
- **A change nobody used measures noise.** In todo041 no trial called the tool that had changed, and the cost still moved by 25% over 12 pairs. Count uses of the feature in saved trials before choosing tasks, and again before reading the result.

## 4. Self-improvement

- After every experiment, run `scripts/ledger.py add`. Never edit an old line.
- Move measured evidence into `references/levers.md`: hit rate, size of the effect, and the cell it was measured in. The next proposal reads it.
- When a gate or a check of this skill let a bad candidate through, fix the gate first. Add the case to `tests/` when it can be expressed as a test.

## 5. Qualify and publish

See `references/publishing.md`.

- Build the best commit from a clean worktree. Run T4. A/B that build against the climb's best binary to prove they match.
- Runs on paid or hosted models are a later step that the owner starts.
- Prepare the leaderboard manifest. Opening the pull request on the Space needs the person's approval.

## 6. Reporting

- Start with a table: score, ceiling, tokens per solved task, wall clock, for the baseline, the best candidate and the reference harnesses. Say the tier and the number of attempts.
- Then cover what produced the gains, why the climb stopped, and the open pull requests.
- Say plainly what was not verified. A local Glimmer gain is evidence, not a board rank.
