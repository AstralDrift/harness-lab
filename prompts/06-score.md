# Score

Grade from Harbor's files. The agent's last message is not a score.

For each trial directory under `jobs/<job>/`:

- `result.json` is the trial record.
- `verifier/reward.txt` is the reward. A pass is `1`. Anything else that finished is `0`.
- `agent/trajectory.json` is the ATIF trajectory when the harness wrote one.

## Script

Glimmer jobs require a proxy log with an HTTP 200 response that finished or streamed tokens before it was cut. Missing logs and total outages are gaps. The scorer matches proxy request starts to each serial trial’s agent execution window. For old records without execution times it falls back to a job-wide check. Inspect those mixed logs manually. Keep failed diagnostics out of shared-task comparisons.

`scripts/score.py` applies every rule below. Run it on the cell's jobs and paste its table onto the card:

```bash
scripts/score.py jobs/light-glimmer-* --tasks tasks/smoke.txt
scripts/score.py jobs/tb-glimmer-* --ref jobs/tb-glimmer-pi --invalid scorecard/filled/invalid.txt
```

`--ref` adds the paired bootstrap against one job. `--invalid` names trials dropped as invalid. Tokens come from the proxy log `jobs/proxy/<job>.jsonl`. The rules follow, so a reader can check the script.

## Per task

With one attempt, the task score is 0 or 1.

With three attempts, the task score is (number of rewards equal to 1) / (number of scored attempts). An infrastructure failure that exhausted `-r 2` is not a scored attempt. An `AgentTimeoutError` keeps the verifier's reward and is a scored 0 when there is none. A zero reward from a verifier that could not download its test runner is a gap. A task with two scored attempts and one infrastructure exclusion is scored on the two. That is the rule behind the board's two missing results out of 114,660 attempts.

The benchmark score is the mean of the task scores for every task that has at least one scored attempt. Each task weighs the same. A harness is ranked only when that set is the full task list. Until then the card says the harness is partial and gives no rank.

Reliability uses only tasks with three scored attempts of the pinned build. Write three numbers: the mean of those task scores, the share solved on all three attempts, and the share solved on at least one. A trial whose installer printed a different version can fill an empty slot, and the card names the version. It does not count as one of the three for reliability.

## Invalid trials

Drop the trial when `PROTOCOL.md` says it is invalid. If that leaves the task with no scored attempt, the task stays out of the mean and the card lists it under gaps.

## Fill the card

Copy `scorecard/SCORECARD.md` to `scorecard/filled/<job>.md`. Fill every line you can from the files. Leave a line as `unknown` when the file does not say. Do not estimate tokens, tok/s, or VRAM.

## Optional audit

[atif-scan](https://github.com/huggingface/atif-scan) is the board's trajectory checker. The board reads every flagged pass before it counts, and access to the answer is enough even when the scan cannot show the agent used it. A local run of it is a note on the card. It does not turn the card into a board result. A flagged read of hidden tests, a reference solution, an upstream fix, or another transcript makes the trial invalid even if the reward is 1. A fetch that returned nothing does not.

## Compare

Sort harnesses by the benchmark mean on the shared task list. If two means are equal, call them tied. Do not break a tie with wall clock unless the person asked for a time column. Wall clock is a column, not the score.

The board's public chart mixes score and cost. This baseline does not, unless a later card says so in its header.
