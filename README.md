# harness-lab

Benchmark [awl](https://github.com/AstralDrift/awl) against Oppi and goose on Muse Glimmer 1.5 INT4 Q4_K. Pi is the smoke control. See [selection](HARNESSES.md) and the [protocol](PROTOCOL.md). See the [four-harness smoke results](scorecard/smoke-glimmer-s1.md).

## Four-harness smoke run

Read [operator rules](prompts/00-operator.md). Verify the [serve](prompts/01-serve.md), [proxy](prompts/02-reachability.md), [dataset and oracle](prompts/run.md) and [clean awl build](prompts/harnesses/awl.md). Use Harbor 0.24.0 installed via uv, Docker Compose, Bash, Git and Python 3. Harbor installs reference pins inside task containers.

From this directory, check configuration without inference. Choose a fresh suffix for each new job.

```bash
python3 -m unittest discover -s tests
scripts/light.sh pi r2
scripts/light.sh oppi r2
scripts/light.sh goose r2
scripts/light.sh awl r2
```

Append `run` to launch one job when the slot is free. Existing valid reference jobs can be reused on an unchanged deployment. Oppi downloads one checksum-pinned extension via curl. Set `HLAB_STAGE=light` for a separately named light repeat on the same tasks. Score only matching jobs together.

```bash
scripts/score.py jobs/smoke-glimmer-{pi,oppi,goose,awl}-r2 --tasks tasks/smoke.txt
```

## Improve awl

Use the [agent-optimisation skill](skills/agent-optimisation/SKILL.md) with ~/Dev/awl. For a new clean build, set HLAB_SHA to its printed short commit and include that commit in the job suffix. Keep the adapter fixed across variants. Use [light](prompts/04-light.md) to verify wiring, then freeze a wider split for paired controls. Review trajectories before accepting scores. Use [full qualification](prompts/05-full-cell.md) only on request.

## What is already true on this machine

Checked 2026-12-19, while writing this project. Re-check before a run. Do not treat a later status as this snapshot.

- Harbor `0.24.0` is on `PATH` (`harbor --version`). The board's worker pin is `harbor[hf-sandbox]==0.24.0`. This Harbor is the same version with the local Docker environment.
- Weights are on disk: `~/.cache/omarchy/local-ai/models/meta-models--Muse-Glimmer-1.5-30B-GGUF@916bf4e6737f/Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf` (15686273440 bytes), revision `916bf4e6737f6e99751310a7d4c569f21da516aa`. The DFlash2 draft is beside it. `mmproj` is beside it and is not in the launch arguments.
- Local AI recipe `muse-glimmer-1.5-30b.llamacpp.512k.rtx-4090-24gb` was ready. Gateway `127.0.0.1:12434`. Engine log line: `n_slots = 1, n_ctx_slot = 524288`. Draft: `draft-dflash2`, `n_max=15`. Sampling in the recipe: temperature 1.0, top_p 0.95, top_k 64, `--jinja`.
- The gateway's `/v1/models` reported `max_model_len` 1048576, the trained window. The proxy reports the engine's 524288 instead.
- UFW is on with input policy DROP, so a task container cannot reach a forwarder on the host. The proxy sits on the gateway's Docker network instead (`prompts/02-reachability.md`). Checked from a throwaway container on 2026-12-19.
- That ready deploy listed agent `awl` and folder `/home/astraldrift/AI/awl`. Leave it alone until that session is finished. One model on the GPU.

## Layout

- `prompts/` — the procedure, one file per stage and per harness.
- `tasks/` — pinned task names and the smoke list.
- `compose/gateway-net.yaml.in` — the Harbor overlay that puts task containers on the gateway's network, where the proxy runs.
- `scripts/` — proxy, light runner and scorer.
- `skills/agent-optimisation/` — the climb procedure and its references.
- `PLAN.md` — what is not built yet.
- `scorecard/SCORECARD.md` — blank card. Filled cards go in `scorecard/filled/`, which is gitignored.
- `cache/`, `jobs/` and `climbs/` — clones, Harbor output, proxy logs, climb state. Gitignored.
- `local.env` — the proxy's address, written by `scripts/proxy-up.sh`. Gitignored. No secret in it.

## Ten-task tuning run

Use `scripts/wide10.sh TAG` with a fresh suffix on an idle deployment. It checks configurations, runs each harness serially, and writes scores under `scorecard/filled/wide10-TAG`. The ten development tasks are frozen in `tasks/wide10.txt`. Reserve independent tasks for confirmation.

For a serial awl job with one attempt per task, run `python3 scripts/measure.py wide10-glimmer-awl-TAG wide10`. This counts requests that started after a Harbor agent timeout separately when they match awl session timestamps before the trial finished. Those calls still cost model time. They cannot turn a timeout into a pass. Missing or ambiguous trial coverage stops measurement.

Watch a running batch with `watch -n 15 python3 scripts/progress.py TAG`. The wide10 runner pins awl to the original W1 baseline (b0041d3). The [reliability experiments](scorecard/awl-reliability-w1.md) used a later control (29981ce) and separate job tags.

## Release comparison

Use the same clean awl checkout for the binary and adapter. Build the candidate as in [the awl instructions](prompts/harnesses/awl.md), then run these sequentially from the repository root with the model slot free.

```bash
export HLAB_SHA=$(git -C ~/Dev/awl rev-parse --short HEAD)
HLAB_STAGE=wide10 scripts/wide10.sh "rc-$HLAB_SHA" awl &&
HLAB_STAGE=wide20 scripts/wide10.sh "rc-$HLAB_SHA"
```

The first stage repeats W1 for awl alone. The second runs Pi, Oppi, goose and awl on 20 distinct text tasks outside W1 and smoke. This is a curated local comparison. The two stages have separate results and should be scored separately. Use fresh tags on retries. Run `python3 scripts/progress.py TAG wide20` for the second stage. Each output folder records the awl revision, harness list, task list and Harbor configurations.

Use `watch -n 15 python3 scripts/paired.py TAG wide20` for a task-by-task view. Awl wins and losses are relative to each reference on the same scored tasks. Pending results, ambiguous retries and gaps are excluded. A shared miss can reflect the task, environment, verifier or model. Repeat disagreements in both directions with the same settings and alternating harness order before attributing differences. Repeat a prespecified sample of agreements as a noise check. Keep diagnostic repeats separate from the original score.

## Short reliability check

CPU policy defaults to host capacity for new runs. Use `HLAB_CPU=task` for the original limits. See [protocol](PROTOCOL.md) before comparing historical runs.

For routine work, use one awl build on four W1 development tasks. These exercise build cost, service lifetime, exact edits and output constraints. Each task runs three times in separate serial jobs, 12 trials total. The list is intentionally enriched for difficult cases. Keep it out of release rankings.

```bash
# Build the binary as described above and point AWL_REPO at the same clean checkout.
scripts/focus.sh TAG       # config only
scripts/focus.sh TAG run   # new tag for each experiment
```

The runner checks the binary hash and clean checkout between rounds. It uses the same lock as the wide runner. Results go to `scorecard/filled/focus4-TAG/results.txt`. Each row shows pass (1) or miss (0) in round order. Pair disagreement counts unlike pairs out of all pairs within a task. For example, 110 gives 2/3. The summary averages across tasks. All and any refer to the number of rounds supplied.

To audit a single completed job use `python3 scripts/awl_qa.py wide10-glimmer-awl-rc-fbc08cb fbc08cb`. This checks each session start for the expected commit, Glimmer, auto mode and sandbox off, and reconciles proxy calls. A commit label alone cannot establish identical binary contents. Use recorded hashes and the same configuration when choosing historical controls.

For a repeat report, supply distinct job names after the commit, for example `python3 scripts/repeat.py SHA focus4-glimmer-awl-TAG-{1,2,3}`. Compare task outcomes, model calls, output tokens and model time. Investigate missing records and cuts before interpreting a difference.

Both wide lists are local selections from the official Terminal-Bench 2.1 pin. Wide20 covers 20 of 87 tasks in the board's terminal track, one attempt each. It omits DeepSWE, the full trajectory audit and repeated-attempt analysis used by the [leaderboard](https://huggingface.co/spaces/harness-hub/harness-leaderboard/blob/main/README.md). Once a task informs a patch it becomes development evidence. Reserve fresh tasks for confirmation.

## Matched public results without inference

The [public verdict archive](https://huggingface.co/buckets/harness-hub/harness-leaderboard/tree/results) targets three scored attempts per task. The following reports select only the terminal tasks on each local list. No trajectories or reference solutions are needed. The download URL tracks the board, so the script checks the SHA-256 of the December 20 v0.1.20 snapshot and refuses changed archives. Keep your verified copy.

```bash
mkdir -p cache/board-v0.1.20
curl --fail --location --no-clobber https://huggingface.co/buckets/harness-hub/harness-leaderboard/resolve/results/trials.csv.gz -o cache/board-v0.1.20/trials.csv.gz
python3 scripts/board.py wide10 --tag rc-fbc08cb
python3 scripts/board.py wide20
```

For Qwen4 FP8 high and Inkling 2 Mini max, the script shows the median and highest task-mean across 25 harnesses, plus two fixed references. It excludes infrastructure attempts. These are descriptive results on selected tasks, with different models, environments and effort settings. Selecting the highest observed result favors lucky runs. This comparison cannot isolate a harness effect. Use local reference runs only for questions the public data cannot answer.

## Live tool activity

Run `python3 scripts/live.py TAG wide20` in another terminal from this folder. Use `wide10` for W1. Add `--once` for a snapshot. The view refreshes every three seconds, reading session events, proxy timing and trial results. Docker process statistics show average CPU over the life of the busiest visible process. A long pause in replies may be a tool running. Pi and awl have structured event support. Raw command arguments, file contents and reasoning are omitted. Ctrl+C exits the viewer independently of the job.
