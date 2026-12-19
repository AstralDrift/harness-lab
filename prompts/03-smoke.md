# Smoke

Goal: one harness, three Terminal-Bench tasks, one attempt. Pi is the first harness.

Read `00-operator.md`, `01-serve.md`, `02-reachability.md`, and `prompts/harnesses/pi.md`. Then `run.md`.

## Tasks

`tasks/smoke.txt`:

- `fix-git`
- `log-summary-date-ranges`
- `cancel-async-tasks`

Pass each as `-i`. Also pass `-x qemu-startup -x qemu-alpine-ssh` so a typo cannot widen the job.

## Command shape

`JOB=smoke-glimmer-pi`, `MODEL=openai/muse-glimmer-1.5`, `EFFORT=xhigh`, `ATTEMPTS=1`, `AGENT=pi`, dataset path from `run.md`, agent flags from the Pi file. A Qwen4 smoke, if you run one later, is `smoke-qwen4-pi` and follows `01-serve-qwen4.md`.

Run `--print-config` first. Then run the job.

## Done when

- The oracle job for `fix-git` has reward 1, or the scorecard says why it does not.
- Three Pi trials exist under `jobs/smoke-glimmer-pi/`, and `jobs/proxy/smoke-glimmer-pi.jsonl` has their requests.
- Each trial has `result.json`. A missing result with an infrastructure exception can be retried. A missing result after the retries is a gap, and the task stays out of the mean.
- `prompts/06-score.md` has been followed for this job.
- You did not start a second harness.

A smoke score is a wiring check plus a three-task sample. It is not the baseline ranking. The ranking starts in `04-light.md`, on this same task list, after Pi has a scored smoke.
