# Scorecard

Job:

Cell: glimmer | qwen4

Stage: smoke | light | full

Date:

## Serve

- Recipe id:
- Weight file and revision:
- `n_ctx_slot` from the engine log:
- Draft:
- Vision: off
- Gateway port:
- URL the container used:
- Effort:
- `-n`:
- `-k`:
- Harbor version:

## Dataset

- Benchmark:
- Commit (`git rev-parse HEAD`):
- Tasks included:
- Tasks excluded, and why:
- Online or offline, if DeepSWE:

## Harness

- Board name and pin:
- Harbor `-a` and version flag:
- Version the installer printed:
- Agent flags that differ from the harness file:
- Shipped cap or temperature, if the trajectory shows one:

## Trials

| Task | Attempt | Reward | Exception | Invalid? | Trajectory |
| --- | --- | --- | --- | --- | --- |
|  |  |  |  |  |  |

## Means

- Tasks with at least one scored attempt:
- Tasks with no scored attempt:
- Benchmark mean (ranked only if every task has an attempt):
- Reliability mean, share solved on all three, share solved on at least one:
- Attempts that used a different build:
- Wall clock of the job:
- Prompt, completion and cached tokens (`scripts/score.py`; source `proxy` or `harbor`):
- Proxy line from `scripts/proxy-up.sh` (model, window, effort):

## Local rules that apply to this card

Copy the local rules from `PROTOCOL.md` that this job actually ran under. One line each.

## Claim this card can support

One sentence. A smoke card can say whether Pi finished three tasks. A light card can rank harnesses on the named list. A full card can give a Terminal-Bench mean, a DeepSWE mean, and a headline when both exist.
