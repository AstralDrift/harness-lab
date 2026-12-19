# harness-lab

Two parts, one scoreboard:

1. **Baseline.** Compare coding-agent harnesses on the local models we actually use, in two separate cells: Muse Glimmer 1.5 INT4 Q4_K, and Qwen4 35B-A3B GSQ IQ3_S. The method follows the Hugging Face Harness Leaderboard where this machine can follow it. `MODELS.md` is the reason there are two cells.
2. **Climb.** Improve [awl](https://github.com/AstralDrift/awl), our own harness, against that baseline. `skills/agent-optimisation/SKILL.md` is the procedure: one lever at a time, interleaved controls, a held-out split, and a pull request with proof for every accepted change.

The baseline is a written procedure plus three scripts:

- `scripts/proxy-up.sh` starts the metering proxy every harness talks to.
- `scripts/score.py` scores Harbor jobs by `prompts/06-score.md`.
- `tests/` holds the scorer's tests: `python3 -m unittest discover -s tests`.

It does not install a harness or start a trial by itself.

The board is [harness-hub/harness-leaderboard](https://huggingface.co/spaces/harness-hub/harness-leaderboard). A number from this repository is a local baseline. It is not a row on that board. The board only publishes runs that its maintainers execute. awl reaches the board only through a community manifest (`skills/agent-optimisation/references/publishing.md`).

## Read in this order

1. `MODELS.md` — the chart, the two cells, and the coding and speed notes.
2. `PROTOCOL.md` — what we copy from the board, and what this machine changes.
3. `HARNESSES.md` — which harnesses, which Harbor agent name, which version pin.
4. `prompts/00-operator.md` — the person or agent who runs a stage.
5. The stage prompt: `prompts/03-smoke.md`, then `04-light.md`, then `05-full-cell.md`.
6. One file in `prompts/harnesses/` for the harness under test.
7. `prompts/06-score.md` and `scorecard/SCORECARD.md` after the job finishes.

`prompts/harnesses/awl.md` runs awl as the harness under test.

`prompts/01-serve.md` is the Glimmer preflight. `prompts/01-serve-qwen4.md` is the Qwen4 preflight. `prompts/02-reachability.md` applies to whichever serve is up.

## What is already true on this machine

Checked 2026-12-19, while writing this project. Re-check before a run. Do not treat a later status as this snapshot.

- Harbor `0.24.0` is on `PATH` (`harbor --version`). The board's worker pin is `harbor[hf-sandbox]==0.24.0`. This Harbor is the same version with the local Docker environment.
- Weights are on disk: `~/.cache/omarchy/local-ai/models/meta-models--Muse-Glimmer-1.5-30B-GGUF@916bf4e6737f/Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf` (15686273440 bytes), revision `916bf4e6737f6e99751310a7d4c569f21da516aa`. The DFlash2 draft is beside it. `mmproj` is beside it and is not in the launch arguments.
- Local AI recipe `muse-glimmer-1.5-30b.llamacpp.512k.rtx-4090-24gb` was ready. Gateway `127.0.0.1:12434`. Engine log line: `n_slots = 1, n_ctx_slot = 524288`. Draft: `draft-dflash2`, `n_max=15`. Sampling in the recipe: temperature 1.0, top_p 0.95, top_k 64, `--jinja`.
- The gateway's `/v1/models` reported `max_model_len` 1048576, the trained window. The proxy reports the engine's 524288 instead.
- UFW is on with input policy DROP, so a task container cannot reach a forwarder on the host. The proxy sits on the gateway's Docker network instead (`prompts/02-reachability.md`). Checked from a throwaway container on 2026-12-19.
- That ready deploy listed agent `awl` and folder `/home/astraldrift/AI/awl`. Leave it alone until that session is finished. One model on the GPU.

## Stages

| Stage | Tasks | Attempts | Harnesses | What it answers |
| --- | --- | --- | --- | --- |
| Smoke | 3 named Terminal-Bench tasks | 1 | Pi, Glimmer cell first | The container can grade, and one harness can call the model. |
| Light | The same 3, then a wider slice you name | 1 | First wave, then awl, one cell at a time | A harness ranking per model, with awl in it. |
| Full cell | Board's 87 Terminal-Bench tasks, then DeepSWE | 3 | First wave, one cell at a time | A headline per model. Still not a board score. |

Smoke is the default. A full cell on one RTX 4090 is a long job. Do not start it from a smoke prompt.

## Layout

- `prompts/` — the procedure, one file per stage and per harness.
- `tasks/` — pinned task names and the smoke list.
- `compose/gateway-net.yaml.in` — the Harbor overlay that puts task containers on the gateway's network, where the proxy runs.
- `scripts/` — the proxy launcher and the scorer.
- `skills/agent-optimisation/` — the climb procedure and its references.
- `PLAN.md` — what is not built yet.
- `scorecard/SCORECARD.md` — blank card. Filled cards go in `scorecard/filled/`, which is gitignored.
- `cache/`, `jobs/` and `climbs/` — clones, Harbor output, proxy logs, climb state. Gitignored.
- `local.env` — the proxy's address, written by `scripts/proxy-up.sh`. Gitignored. No secret in it.
