# Operator

You run one stage of the local harness baseline. You follow this file, then the stage file, then one harness file.

Work from the repository root (`~/Dev/harness-lab` on this machine).

## Before any command that uses the GPU or the network

1. Read `~/.local/state/omarchy/local-ai/deploy/muse-glimmer-1.5-30b.llamacpp.512k.rtx-4090-24gb/status.json`.
2. Read the sibling `config.json` for `port`, `agent`, and `folder`.
3. If `state` is `ready` and `agent` or `folder` is a session you did not start for this baseline, stop. The 2026-12-19 deploy was agent `awl` in `/home/astraldrift/AI/awl` on port 12434. Do not `docker stop` that container. Do not start Harbor. Ask the person whose session it is.
4. If the GPU is in a game, stop. Disk checks and `harbor run --print-config` are fine. A trial is not.
5. One model on the card. If `nvidia-smi` shows another model process, stop.

## What you may change

- `local.env` (gitignored), written by `scripts/proxy-up.sh`.
- The `hlab-proxy` container, started and stopped by `scripts/proxy-up.sh`.
- `cache/` for the benchmark clones.
- `jobs/` for Harbor output and `jobs/proxy/` for the proxy's request logs.
- `scorecard/filled/` for a finished card.

## What you leave alone

- `~/.config/omarchy/plugins/sero.local-ai/recipes.json`
- The GGUF files
- EFI, Limine, and the Samsung data disk
- Any harness config outside this directory
- The firewall

## Order

1. `01-serve.md` until the server facts are written on the scorecard.
2. `02-reachability.md` until a throwaway container gets `/v1/models` through the proxy.
3. Clone the benchmark (`03-smoke.md`).
4. `harbor run --print-config` with the smoke command. Read it. Then the smoke job.
5. Score with `06-score.md`.
6. Light only after smoke has one scored Pi trial.
7. A full cell only after the person asks for it.

## One job at a time

`-n 1`. Wait until the job directory has a finished trial before the next harness. A second Harbor process against the same slot splits the task timeout.

## Cheating

Do not open a task's `tests/` or `solution/` to help the agent. Do not paste a reference patch into the harness. Do not add a task-specific instruction with `--extra-instruction`. If you already saw the tests, mark the trial invalid.

## When a command fails

Record the command, the exit code, and the error text on the scorecard. Fix the pin or the URL only in the way the harness file allows. Do not switch the model, raise `-n`, or drop `--effort` to make a trial pass.
