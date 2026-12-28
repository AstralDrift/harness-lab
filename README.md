# harness-lab

A coding agent is a model plus a harness: the program that gives the model its tools, its prompt and its memory. This lab makes one harness, [awl](https://github.com/AstralDrift/awl), solve more tasks, using cost and elapsed time to break ties. The model stays the same, Muse Glimmer 1.5 on one graphics card. Each idea is one change to awl, measured against the version before it on the same Terminal-Bench tasks, and kept only if it wins twice, on different tasks.

## Result so far

As of 2026-12-23, over the nine experiments in the [ledger](scorecard/experiments.jsonl):

- **No gain is confirmed yet.** One change was accepted, under an older rule that asked for one trial: "start with the simplest solution" cost 27% less over 24 pairs, with 19 solves on both sides. On 13 other tasks it cost 144% more and solved 11 against 12, so it did not repeat. Today's rule would not have accepted it.
- Seven were rejected, that repeat among them. One has to run again, because its tasks never used the change.
- Against another harness there is one older run: 20 tasks, one attempt each. awl 0.3.0 solved 14 and Pi 16, and Pi cost 37% less per task. No newer awl has been compared.

One task's cost varies about threefold from run to run, so a dozen pairs show only a large effect. None of this is a leaderboard score. What comes next is in [PLAN.md](PLAN.md).

## Before the first run

```bash
scripts/ready.py               # for light.sh, wide10.sh and focus.sh. HLAB_STAGE and HLAB_SHA choose the stage and the awl build
scripts/ready.py --local-llm   # for local-llm.sh on Terminal-Bench, which starts a proxy of its own
```

It goes through what a run needs: Docker and Compose, Harbor, the model's gateway and engine, the proxy and `local.env`, the way from a container to the proxy, the dataset, the awl build, and whether another job uses the model, also a program outside this lab whose request is in progress. Each line is `ok`, or `WRONG` with the command that fixes it. It exits 1 when a run could not start. It repairs nothing and sends no completion; the one container it starts asks the proxy for its model list and is removed. The runners make the same checks and stop with the same words.

- **After a reboot, or when the model or the proxy was restarted,** run it again. The proxy is gone then or has another address, and `local.env` still names the old one. `scripts/proxy-up.sh xhigh local.env` renews both.
- **From awl:** its sandbox hides Docker and the network from the model's commands, so no benchmark can start there. Run the scripts in your own terminal, or at awl's prompt with a leading `!`.

The steps in full: [serve](prompts/01-serve.md), [proxy](prompts/02-reachability.md), [dataset](prompts/run.md), [awl build](prompts/harnesses/awl.md).

## Improve awl with Glimmer alone

To start from the causes of missed tasks, with cheap checks before whole runs, use [the four-rung loop](loop.md). This section is the older climb, where every change goes straight to paired runs.

Use a fresh climb in a prepared lab with an idle model slot. Keep the same model server, quantization, context, sampling and effort throughout. This mode uses the configured endpoint. Check that it serves the intended local model. No hosted supervisor is invoked, even if one was selected earlier. The local model chooses and writes one change at a time. The lab builds and tests it, then compares the candidate with the current reference.

```bash
python3 scripts/ready.py docker harbor model proxy dataset slot &&
python3 scripts/climb.py init muse1 --local --awl ~/Dev/awl --base "$(git -C ~/Dev/awl rev-parse origin/main)" &&
python3 scripts/climb.py loop muse1 --dry-run &&
python3 scripts/climb.py status muse1
```

The dry run uses invented results. For one real step on an idle GPU, run `python3 scripts/climb.py loop muse1 --steps 1 --hours 6`. Time is checked between phases. Inspect `python3 scripts/climb.py status muse1 --json` before requesting another step. Repeating the loop after a completed step starts a new one. To pause between phases, use `touch climbs/muse1/STOP`.

- Defaults are Muse Glimmer 1.5 at xhigh effort and the two disjoint development sets below. Each round uses eight tasks twice per arm, or 32 task executions before retries. Supply both task lists to override them.
- By default `signals.md` and trial files require the reference binary, adapter, environment, dataset, model, effort and serving fingerprint to match. The launcher stamps completed A/B jobs before saving them. It checks the running proxy, gateway and engine around each trial, including the model filename, sampling flags, 262144 context and explicit f16 K and V caches. Deployment IDs and start times make a restart a new setup. This trusts the local container configuration and does not hash the weights or detect in-process hot swaps.
- Unstamped, altered, ambiguous and request-level sampling override trials are excluded. An empty selection means the worker only has source and decision history. Use `--historical-evidence` at init to include labeled mismatches, historical measurements and the ledger. Protected tasks and second-stage trajectories remain excluded. An unknown current setup cannot establish a match.
- For cheap non-promoting screens or one frozen evaluation, see [discovery and bundles](discovery.md). Use `--mode discover` or `--mode bundle` explicitly.
- By default climbs use [solves-v2](paired-rule.md). Pass `--policy PATH` at init with JSON overrides, for example `{"looks":3,"retries":1,"alpha":0.05,"min_tasks":5,"min_gain":0.02,"saving":0.05,"warning_ratio":2,"time_weight":0.25}`. The frozen task count times repeats sets pairs per look. A stage permits at most that many pairs times looks. Each arm gets up to the registered technical retries. Use `--rule legacy` for reproduction only.
- One night can end between phases with STOP. After checking status and removing your STOP file, repeat the loop command to continue the same step. A promising result adds a full batch without discarding earlier observations. Preserve the private `.pairs` files. Inconclusive results never count toward the rejection streak. Do not extend an exhausted plan.
- An accepted build becomes the next worker and reference within this climb. Nothing is merged. Review the patch before using it elsewhere. Changing lab code invalidates existing evaluator hashes, so keep active climbs in their own checkout.

### Send an accepted local change to AWL for review

Publication is off by default. On an idle machine with a trusted local proxy, authenticated Git over HTTPS and GitHub CLI access to AstralDrift/awl, choose **one** command.

```bash
# Run one live step and publish only if this run adds an accepted change
python3 scripts/climb.py loop muse1 --steps 1 --hours 6 --draft-awl

# Or publish an already reviewed stack, including after an interrupted push
python3 scripts/climb.py draft-awl muse1
```

Both commands authorize a public branch and draft PR on success. Every live climb now requires local review inference before promotion, even without publication. Keep the operator's AWL Git identity and hook prerequisites configured. Start from unpatched AWL main. If main moves, validate again on a fresh base. The review and publication phase can run past the loop time budget.

1. The lab checks every accepted step against both rounds, the pinned configuration and the final binary and source hashes.
2. Before each reference change, a fresh local conversation checks correctness, generality and benchmark leakage. It gets the hypothesis, change rules, pinned AWL AGENTS.md when present and cumulative diff without the author conversation, shell access or GitHub credentials. It identifies a risk and selects an extra test suite. The lab rebuilds in isolation, requires the identical binary and reruns the gates plus the selected suite. The same model reviews those results in the new conversation. This offers a second look from the same weights. It does not establish independent model agreement.
3. A veto preserves the previous reference and the measurement ledger. Missing or malformed approval blocks promotion. Each candidate keeps promotion.json locally. Publication verifies the chain of approvals and cannot ask for another vote. Dry runs use disposable state and cannot promote a live reference.
4. The lab uses a temporary clone, AWL's normal commit and push hooks and a branch derived from the base and diff. It opens one cumulative **draft** per distinct result. The diff, changed filenames, hashes and aggregate measurements become public. Raw logs and task lists stay local. Repeating the command reuses matching published work. A partial failure may leave a branch without a PR.

Have a frontier model or maintainer review the diff and AWL CI before deciding whether to merge. The lab cannot mark a draft ready or merge it through these commands.

## Start a supervised climb

A stronger model supervises: it reads the evidence, picks an idea and reviews the change. The local model, working in awl, writes it. Scripts test it, run the trials and decide; neither model can change a verdict. A hosted supervisor receives awl's source and redacted logs, and `--send-evidence` is your consent to that.

You need the model served, the proxy, the dataset and Harbor 0.24.0 first: `scripts/ready.py docker harbor model proxy dataset slot` ([above](#before-the-first-run)). Then, from this folder:

```bash
python3 scripts/climb.py setup                                        # which supervisors are installed
python3 scripts/climb.py setup --supervisor claude --send-evidence    # or codex, antigravity, gemini
python3 scripts/climb.py init first --awl ~/Dev/awl --base "$(git -C ~/Dev/awl rev-parse origin/main)" \
  --tasks configure-git-webserver,kv-store-grpc,pypi-server,nginx-request-logging,polyglot-c-py,sqlite-with-gcov,distribution-search,modernize-scientific-stack \
  --second-tasks build-cython-ext,openssl-selfsigned-cert,sanitize-git-repo,git-multibranch,regex-log,sqlite-db-truncate,largest-eigenval,multi-source-data-merger
python3 scripts/climb.py loop first --dry-run                         # a whole step without a model
python3 scripts/climb.py loop first --steps 1 --hours 6               # the real thing
```

No climb has run with a live model yet. How it works, how to stop it and how to supervise from your own chat window: [Self-improvement loop](#self-improvement-loop).

The harnesses compared are in [HARNESSES.md](HARNESSES.md), the rules in [PROTOCOL.md](PROTOCOL.md), the four-harness smoke run in [its scorecard](scorecard/smoke-glimmer-s1.md).

## Four-harness smoke run

Read [operator rules](prompts/00-operator.md) and run `scripts/ready.py` ([above](#before-the-first-run)). Check the [oracle](prompts/run.md) once. Use Harbor 0.24.0 installed via uv, Docker Compose, Bash, Git and Python 3.12 or newer. Harbor installs reference pins inside task containers.

From this directory, check configuration without inference. Choose a fresh suffix for each new job.

```bash
tests/run.py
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
- That ready deploy listed agent `awl` and folder `~/AI/awl`. Leave it alone until that session is finished. One model on the GPU.

## Layout

- `prompts/` — the procedure, one file per stage and per harness.
- `tasks/` — pinned task names and the smoke list.
- `compose/gateway-net.yaml.in` — the Harbor overlay that puts task containers on the gateway's network, where the proxy runs. `compose/offline-net.yaml.in` is the one for offline tasks: proxy only.
- `scripts/` — the check before a run (`ready.py`), proxy, runners (`local-llm.sh` for the public local model board's setup), scorer, paired experiments, targets, task splits and ledger.
- `scorecard/experiments.jsonl` — the experiment ledger.
- `research/` — awl's earlier log of experiments and three small test sets of its behaviour ([research/README.md](research/README.md)).
- `AGENTS.md` — what an agent working here must know. `CLAUDE.md` and `GEMINI.md` point to it.
- `skills/agent-optimisation/` — the climb procedure and its references.
- `loop.md` — start the self-improvement loop, from a missed task to an accepted change.
- `PLAN.md` — the current state, what comes next, and what is not built yet.
- `scorecard/SCORECARD.md` — blank card. Filled cards go in `scorecard/filled/`, which is gitignored.
- `cache/`, `jobs/` and `climbs/` — clones, Harbor output, proxy logs, climb state. Gitignored.
- `local.env` — the proxy's address, written by `scripts/proxy-up.sh`. Gitignored. No secret in it.

## Ten-task tuning run

Use `scripts/wide10.sh TAG` with a fresh suffix on an idle deployment. It checks configurations, runs each harness serially, and writes scores under `scorecard/filled/wide10-TAG`. The ten development tasks are frozen in `tasks/wide10.txt`. Reserve independent tasks for confirmation.

For a serial awl job with one attempt per task, run `python3 scripts/measure.py wide10-glimmer-awl-TAG wide10`. Requests that started after a Harbor agent timeout are included in the totals and also shown as `late_calls` when they match awl session timestamps before the trial finished. A failed request that a later call in the same trial recovered from is counted in `failed_calls`. Missing or ambiguous trial coverage stops measurement. Harbor still runs the verifier after an agent timeout, and its verdict is the score, so a timed-out trial can pass.

Watch a running batch with `watch -n 15 python3 scripts/progress.py TAG`. The wide10 runner pins awl to the original W1 baseline (b0041d3). The [reliability experiments](scorecard/awl-reliability-w1.md) used a later control (29981ce) and separate job tags.

## Release comparison

Use the same clean awl checkout for the binary and adapter. Build the candidate as in [the awl instructions](prompts/harnesses/awl.md), then run these sequentially from the repository root with the model slot free.

```bash
export HLAB_SHA=$(git -C ~/Dev/awl rev-parse --short HEAD)
HLAB_STAGE=wide10 scripts/wide10.sh "rc-$HLAB_SHA" awl &&
HLAB_STAGE=wide20 scripts/wide10.sh "rc-$HLAB_SHA"
```

The first stage repeats W1 for awl alone. The second runs Pi, Oppi, goose and awl on 20 distinct text tasks outside W1 and smoke. This is a curated local comparison. The two stages have separate results and should be scored separately. Use fresh tags on retries. Run `python3 scripts/progress.py TAG wide20` for the second stage. Each output folder records the awl revision, harness list, task list and Harbor configurations.

Use `watch -n 15 python3 scripts/paired.py TAG wide20` for a task-by-task view. Awl wins and losses are relative to each reference on the same scored tasks. Pending results, ambiguous retries and gaps are excluded. A line above the matrix names jobs that ran under different CPU policies. A shared miss can reflect the task, environment, verifier or model. Repeat disagreements in both directions with the same settings and alternating harness order before attributing differences. Repeat a prespecified sample of agreements as a noise check. Keep diagnostic repeats separate from the original score.

## Short reliability check

CPU policy defaults to host capacity for new runs. Use `HLAB_CPU=task` for the original limits. See [protocol](PROTOCOL.md) before comparing historical runs.

For routine work, use one awl build on four W1 development tasks. These exercise build cost, service lifetime, exact edits and output constraints. Each task runs three times in separate serial jobs, 12 trials total. The list is intentionally enriched for difficult cases. Keep it out of release rankings.

```bash
# Build the binary as described above and point AWL_REPO at the same clean checkout.
scripts/focus.sh TAG       # config only
scripts/focus.sh TAG run   # new tag for each experiment
```

The runner checks the binary hash and clean checkout between rounds. It uses the same lock as the wide runner. Results go to `scorecard/filled/focus4-TAG/results.txt`. Each row shows pass (1) or miss (0) in round order. Pair disagreement counts unlike pairs out of all pairs within a task. For example, 110 gives 2/3. The summary averages across tasks. All and any refer to the number of rounds supplied.

To audit a single completed job use `python3 scripts/awl_qa.py wide10-glimmer-awl-rc-fbc08cb fbc08cb`. This checks each session start for the expected commit, Glimmer, auto mode and sandbox off, and reconciles proxy calls. A commit label alone cannot establish identical binary contents. The repeat report rejects runs whose system prompt size differs under one commit, but it cannot see other patches or environment settings. Use recorded hashes and the same configuration when choosing historical controls.

For a repeat report, supply distinct job names after the commit, for example `python3 scripts/repeat.py SHA focus4-glimmer-awl-TAG-{1,2,3}`. Compare task outcomes, model calls, output tokens and model time. Investigate missing records and cuts before interpreting a difference.

Both wide lists are local selections from the official Terminal-Bench 2.1 pin. Wide20 covers 20 of 87 tasks in the board's terminal track, one attempt each. It omits DeepSWE, the full trajectory audit and repeated-attempt analysis used by the [leaderboard](https://huggingface.co/spaces/harness-hub/harness-leaderboard/blob/main/README.md). Once a task informs a patch it becomes development evidence. Reserve fresh tasks for confirmation.

## Paired experiments

`scripts/ab.py` compares two awl binaries, or two settings of one, in alternating order with one trial per job. Describe the experiment in a JSON file:

```json
{"name": "literal-1", "model": "muse-glimmer-1.5", "effort": "xhigh", "first_job": 900,
 "tasks": ["pypi-server", "kv-store-grpc", "pypi-server", "kv-store-grpc"],
 "arms": [{"label": "simple", "binary": "/path/simple", "sha256": "..."},
          {"label": "literal", "binary": "/path/literal", "sha256": "...", "env": {"AWL_THINK_MAX": "4096"}}]}
```

```bash
set -a; source local.env; set +a
python3 scripts/ab.py check exp.json    # hashes, tasks, job numbers, settings, endpoint; no inference
python3 scripts/ab.py run exp.json      # takes the wide runner's lock
python3 scripts/ab.py report exp.json   # any time
```

Beside each binary lies its source, in a file named after the binary's hash: the base commit, then the diff if there is one. `check` refuses a new experiment without it. `git apply` skips the first line, so the file rebuilds the source.

```bash
git -C "$TREE" add -N .   # new files belong to the diff too
{ echo "commit $(git -C "$TREE" rev-parse HEAD)"; git -C "$TREE" diff HEAD; } > "$(dirname "$BINARY")/$(sha256sum < "$BINARY" | cut -c1-64).patch"
```

Repeat a task in the list for more pairs. Each trial uses the next job number, from `first_job`. Run again after an interruption: finished trials are read from disk, and no job is run twice. The numbers belong to the first experiment that claims them: `versus.py` when it writes the file, `ab.py run` before its first trial. A claim is one file per number in `jobs/claims/`, and a second experiment is refused with the owner's name, wherever its file is kept. To free the numbers of an experiment that will never run, delete the files there that hold its name. Infrastructure gaps are left out with their pair. `env` takes only settings that reach awl and that the binary knows. Files such as `AWL_SYSTEM` are refused, because the adapter uploads only the binary. `check` also refuses another Harbor or dataset than the pinned ones, and an awl adapter that puts the task text on a command line ([why](PROTOCOL.md)). Harbor deletes a failed attempt before it retries; its logs are kept in `jobs/attempts/JOB/`.

The same report works on whole jobs of any harness:

```bash
python3 scripts/ab.py report --jobs awl=wide20-glimmer-awl-rc-fbc08cb pi=wide20-glimmer-pi-rc-fbc08cb --ref pi --tasks tasks/wide20.txt
```

A report gives no percentage and no overall figure for an arm until every planned trial has ended and every task has a verdict. Until then it says how many were solved, of how many finished, of how many planned.

Cost is in relative units, not dollars: 1,000 uncached input tokens cost 1, at in:cached:out = 0.15:0.03:0.5 (`--price` changes it). Overall N weights score by N% and cost by the rest, each against the best arm with full coverage.

## awl against another harness

`scripts/versus.py` writes such an experiment, with the rules that decide it: the tasks, the rounds, the main measure, what counts as a win and when it stops. They are fixed before the first trial. `ab.py` refuses to go on when they change, and gives a verdict only after the last round. Every round takes each task once per harness, one straight after the other. The lead changes from task to task, and on each task from round to round.

```bash
python3 scripts/versus.py rematch /path/awl COMMIT --first-job 500   # against Pi, wide20, 3 rounds
mkdir -p cache
scripts/record-up.sh > cache/recorded.env          # a relay in front of the proxy; it keeps every request and reply
set -a; source cache/recorded.env; set +a
python3 scripts/ab.py run scorecard/filled/rematch.json --round 1    # then 2 and 3; without --round, all of them
python3 scripts/ab.py report scorecard/filled/rematch.json           # any time
python3 scripts/records.py check scorecard/filled/rematch.json       # is every record there?
python3 scripts/records.py pages scorecard/filled/rematch.json       # what each trial did, and a page for each task only one solved
```

`--against pi oppi goose` takes others or several at once. All get the same CPU policy, time limits, proxy and effort. Pi and Oppi are told the served window and that a reply may fill it. Harbor alone tells Pi neither, and Pi then assumes 128,000 and 16,384 tokens. `--window pi=128000` makes Pi summarise near 111,600 tokens; use it when awl gets `AWL_CTX=128000` and you want to compare the harnesses and not the settings.

Everything lies in `jobs/`, which git ignores, and nothing is deleted:

| Record | Place |
| --- | --- |
| every request and reply in full, with its times | `jobs/bodies/JOB.jsonl` (`record.calls()` reads it) |
| tokens, times, status and the settings that reached the model, per call | `jobs/proxy/JOB.jsonl` |
| the harness's own session and output, `trajectory.json` | `jobs/JOB/TASK__*/agent/` |
| version, settings, prompt digest, CPU policy | `config.json`, `lock.json`, `result.json` in `jobs/JOB/TASK__*/` |
| verdict and the grader's log | `jobs/JOB/TASK__*/verifier/` |
| attempts that Harbor threw away | `jobs/attempts/JOB/` |
| the table, the pages, and the SHA-256 of every file above | `jobs/pages/NAME/` |

The pages are for learning how a harness works. Rule 7 of [PROTOCOL.md](PROTOCOL.md) holds: nothing from a task's tests or solution goes into awl or a prompt. Nor does any of it go on a page: `scripts/hidden.py` compares every thought, command and output with the task's own files in `cache/` and with the grader's log, also when it is encoded, cut up or renamed. It leaves out a text whole when the two share something or when they cannot be compared, and says so there. The names of tools, and those of a trial's files in `records.json`, go through the same comparison. That also hides harmless texts. A short answer such as 42 or a single word is hidden where it stands as an answer: alone on a line, or next to a word that announces one or to a name beside it in the test. Hidden everywhere, it would make the pages useless. On made-up ordinary sessions (`tests/sessions.py`) this rule leaves out 9 of 852 texts, against 4 without it. A short answer that nothing marks as one, and one ordinary word of a test, are not recognised. Rare encodings (base85, uuencode, octal, rot47, compressed hex) can pass the page filter. When a file of the task's tests or solution or the grader's folder is missing or cannot be read, no text is shown at all, and one line says why. Which files belong to a task is what its commit under `cache/` lists, so a task that ships no solution is shown as usual. Reports count failing tests and do not name them. Pages made before this rule may hold hidden tests: make them again before anyone reads them.

### A public reference for Pi on Glimmer

The [local model board](https://huggingface.co/spaces/OpenEvals/local-llm-leaderboard), read on December 25 at revision 4be7a6f4, has Pi on Glimmer UD-Q4_K_XL at 75.0% of Terminal-Bench 2.1 (95% interval 66.8 to 83.2, the mean of two attempts at each of 88 tasks), NVFP4 at 75.9% (one attempt) and Q8_0 at 80.7% (two). It gives no results per task, so this is a reference for the whole benchmark and not for wide20. Its server's settings are only partly known ([below](#against-the-public-local-model-board), "The model server"). Its setup differs from the one above: Pi 1.10.0, 2.5 times the time limits, a 262,144-token window, default effort and four trials at once. The next section runs that setup here.

## Against the public local model board

`scripts/local-llm.sh` runs awl and Pi 1.10.0 on Glimmer UD-Q4_K_XL under the setup of the [local model board](https://huggingface.co/spaces/OpenEvals/local-llm-leaderboard), as its methodology page and its runner described it on December 23. One command writes the experiment with its rules, starts a proxy and a relay of its own, runs, checks the records and writes the pages. Give the same command again to go on after an interruption.

```bash
# awl alone on the 20 tasks it was developed with: a shakedown, never a score
scripts/local-llm.sh shakedown NAME BINARY COMMIT
# Pi 1.10.0 on the tasks in a file, one name per line, for finding causes and not a score, with a page per task beside awl's run AWL_RUN
scripts/local-llm.sh causes NAME LIST AWL_RUN
# all 88 tasks: awl alone, Pi alone, or paired
scripts/local-llm.sh full NAME BINARY COMMIT
scripts/local-llm.sh full NAME --harness pi
scripts/local-llm.sh full NAME BINARY COMMIT --harness awl pi
# DeepSWE: 8 tasks to check the setup, never a score, then all 113
scripts/board_setup.py prepare swe
scripts/board_setup.py images all
scripts/local-llm.sh sample NAME BINARY COMMIT
scripts/local-llm.sh deepswe NAME BINARY COMMIT
# 14 tasks that a release's commit draws, never a score: see "Release check"
scripts/local-llm.sh check NAME BINARY COMMIT
```

`WRITE_ONLY=1` in front writes the experiment, prints its rules and stops, so that they can be read before the first trial. `touch jobs/stop-NAME` ends a run after the current task, and `STOP_AFTER=N` in front ends it by itself after N finished tasks, those of earlier starts included. The same command without it goes on. BINARY is a clean build of COMMIT, and `AWL_REPO` (default `~/Dev/awl`) the checkout that holds COMMIT and awl's Harbor adapter. The job numbers are the next free ones, or start at `--first-job N`.

**For days.** A DeepSWE run takes days, and a run started in a terminal ends with that terminal. Let systemd hold it instead, in `~/.config/systemd/user/deepswe.service`:

```ini
[Service]
Slice=background.slice
OOMPolicy=continue
TimeoutStopSec=300
WorkingDirectory=%h/harness-lab
Environment=AWL_REPO=%h/awl PATH=%h/.local/bin:/usr/local/bin:/usr/bin
ExecStart=%h/harness-lab/scripts/local-llm.sh deepswe NAME BINARY COMMIT
StandardOutput=append:%h/deepswe.log
```

- Start, and go on after any end: `systemctl --user daemon-reload`, then `systemctl --user start deepswe`. Finished tasks are not run again. The unit does not start by itself after a reboot: start the model first, with the same settings, then the unit.
- Pause: `touch jobs/stop-NAME`. The run ends after the current task, usually within the hour, at worst after some hours, since one DeepSWE task may take 3.75 hours and its grading 1.25 more. To go on, remove the file and start the unit.
- At once: `systemctl --user stop deepswe`. That loses the current attempt and nothing else. It uses up no try and runs again.
- While it runs, no other program should use the model. It has one slot, and the time awl waits for it counts against the task's limit.
- If the model server has gone, the run waits. To start the server anew and not only its container, end the run with the stop file first: the proxy and the relay sit on the server's Docker network until then.
- Only after some 25 of the 113 tasks can an end be foretold. The slow tasks were left out of the 8 of `sample`, so their time is a lower bound.

| Result | Place |
| --- | --- |
| scores, or for `shakedown`, `causes` and `sample` what was solved | `jobs/pages/NAME/scores.md` |
| rules, costs, pairs, gaps, second tries, busy machine | `jobs/pages/NAME/report.md` |
| unsolved tasks, with a column for the cause | `jobs/pages/NAME/failures.md` |
| both runs of a task side by side | `jobs/pages/side/AWL_RUN-NAME/TASK.md` |

**What is compared.** The harnesses, on one model, one server and the same tasks. Terminal-Bench 2.1 has 89 tasks, and the public board leaves one out ([which](tasks/local-llm.txt)). A paired run takes each task with both harnesses, one straight after the other, and the lead changes from task to task.

**Settings.** The same for each harness:

| | |
| --- | --- |
| window it is told | 262,144 tokens |
| longest reply | 32,768 tokens |
| effort and sampling | named in no request. The server's temperature 1.0, top_p 0.95 and top_k 64 hold |
| time | 2.5 times each task's limits, 3 times for building its container |
| machine | 2 CPUs for a task that asks for up to 2, else 8, and 16 for two tasks. At least 8 GB of memory |
| trials at once | one |
| at the time limit | awl and everything it started in the container is stopped before the grader runs, also a service it left running for the grader. The board's runner stops only the process group of its agent's command, so on Terminal-Bench this can cost awl a task on which its time ran out. Pi in a paired run is not stopped: Harbor leaves it running, and `report.md` counts its late calls |

**The model server.** Pi's published scores came from another server than ours, so a gap to them need not come from the harness. What ours runs is read from the engine's own arguments when a run starts: the model file, the speculative draft model, the key-value cache types, the context and the sampling. It is in the experiment's rules and at the end of `scores.md`, and `python3 scripts/server.py show jobs/pages/NAME/server.txt` prints it. It is not repeated here, because it can change between runs. `scripts/local-llm.sh` starts only with UD-Q4_K_XL, temperature 1.0, top_p 0.95 and top_k 64, and does not go on with an experiment on a server with other settings.

The board publishes its runner ([harbor-hf-jobs](https://github.com/NielsRogge/harbor-hf-jobs), read at d6dac67). For this row it starts llama.cpp b13119 with the UD-Q4_K_XL file of unsloth/Muse-Glimmer-1.5-30B-GGUF, 262,144 tokens for each of four slots, temperature 1.0 and top_p 0.95. It names no top_k, no draft model and no key-value cache type. What its server really ran with for these three is not known to us. A draft model changes the speed, and with it what fits into a time limit. A smaller cache type or another top_k can change the replies.

**The web filter.** In a full run of Terminal-Bench 2.1 the agent gets the web as on the board: a proxy refuses the benchmark's own pages, its mirrors, code search and fetch proxies, and on code hosts every address that holds a long task name. The other modes have none.

- The list is built from two files of the board's runner at a pinned revision. They are fetched, checked by hash and read without being run (`scripts/web_filter.py list`). The rules of the run give the revision, the number of rules and the hash of the list. An experiment written with another list or program, or before the filter, does not go on.
- The proxy runs in a container of its own (`scripts/web-up.sh`). It looks into HTTPS only on the hosts that have a rule for a part of the address, so the task's container is told to trust its certificate. The list is never in the task's container.
- While the agent works, firewall rules set from outside let the container reach the proxy, the model and itself. A harness is installed before they come. Before the grader starts the network is open again, but for the model: Harbor leaves Pi running after its time limit, and it cannot work on. Other programs that an agent left running have the open network then, as the grader has. On the board they stay behind the filter. So only HTTP and HTTPS work, and only for programs that use the usual proxy variables, as on the board. Java and Node's own `fetch` do not use them and reach nothing.
- Where it differs from the board otherwise: a bare IP address over HTTP is refused, so are the machine's own networks, an address is decoded until nothing changes, the Host header counts over plain HTTP too, and websockets do not work over plain HTTP or on the hosts that are looked into.
- Before the first trial a small container checks it: a page of the benchmark is refused, PyPI and the model's address are reached, and nothing is reached past the proxy. Otherwise the run does not start and says why.
- Refused addresses are in `jobs/web/JOB.jsonl`. `records.py check` prints their number for each trial and names a trial that ran without the filter, as one started by `ab.py run` directly does. When the filter is gone at the end of a trial, the trial is spoiled and runs once more.

**DeepSWE's version.** The board runs v1.0 with its own network settings, all 113 tasks, and so does this lab: commit c33fa70, with the board's changes 9dab38d (`scripts/board_setup.py prepare swe`). The agent is offline but for the model, and the grader is online. The grading of three tasks is repaired, since their own reference solutions fail without that: `narwhals-rolling-window-suite`, `skrub-duration-encoding` and `langchain-request-coalescing`. The grader looks at the files as the agent leaves them, so nothing has to be committed. A score on v1.1 or on the 108 tasks that other boards count is on another task set and is not the same measure.

**Git history.** On a DeepSWE task, every remote, branch and tag later than the task's base commit is removed from `/app/.git` before the agent starts, and the later commits themselves where `git gc` works, for every harness, as the board's runner does. By the board's notes `git gc` fails on `goreleaser-retry-publish-auditing` and `opa-rego-rule-profiling`. On a Terminal-Bench task the repository stays as the task ships it, because the board's runner removes nothing there.

Otherwise each keeps its shipped defaults, and `ab.py` refuses an experiment that sets anything else for either. The rules in the experiment file list the settings of each: awl's from `docs/settings.md` at COMMIT, Pi's from `scripts/versus.py`. One thing is on one side only. When Pi's run ends on an empty reply, it is told to go on, up to three times, because the public board does that. awl gets no such help from this lab. When the server cannot parse a reply, the board also continues Pi's session, up to 5 times. It does so since December 23. By [its notes](https://github.com/NielsRogge/harbor-hf-jobs/blob/20ac2ff/PLAN.md) the repeat attempts started before that had no such help, so Pi's published means may be a little low. Here an attempt that ends on such a reply is run once more instead, for either harness.

**One rule for failures.** Harbor's own retries are off. An attempt is spoiled when the model server or the machine ended it: the last request got a 5xx, 408, 429, a broken reply or no answer, no request was sent, the container or the agent did not start, or the grader gave no verdict, also after a timeout. On a Terminal-Bench task it is spoiled too when the grader could not download its tools and so ran no test. The records of the proxy and the relay decide this, not the harness's exit code: awl ends with an error when the server fails, and Pi does not. A reply counts as broken when the server closed or reset the connection or ended the stream without its last event, and not when the harness hung up. Either harness gets one second try, as `JOB-again`. Before every attempt `ab.py` asks the model server itself for one token, since the proxy answers `/v1/models` without it. While the server does not answer, or another `harbor run` is on the machine, it waits, however long that takes, and no try is lost. It says so when a wait begins, when its reason changes and once an hour, and `jobs/stop-NAME` ends a wait too. It stops when the proxy or the relay is gone, after three gaps in a row, and before an attempt with less than 10 GB free on the disk of `jobs/` or of Docker. The free space is looked at every second of a trial: a task that was not solved while less than 2 GB were free is a spoiled attempt too, and one solved all the same stays solved. An attempt during which `ab.py` itself was stopped uses up no try either: the next one is `JOB-again`, or `JOB-again-2` after that. The records of every attempt stay, and the report names each and gives its calls and cost apart.

**What awl has seen.** The rules and the report give the number of earlier awl trials on each task, counted from the results in `jobs/`. Trials that were deleted, or ran elsewhere, are not in it. A full run also shows the tasks without an earlier awl trial by themselves, for every harness that ran.

**The rules cannot change afterwards.** Each trial's record holds a hash of the experiment file. The report, the scores and the pages refuse a file that is not the one the trials ran under. A newer version of these scripts reads what an older one ran, but does not add trials to it when an adapter has changed.

**A busy machine.** Load and free memory are recorded during every trial. A trial is flagged when the 1-minute load is above 16 at the start, at the end or on average, or when less than 2 GB of memory was available at any time. The machine has 32 CPUs. The trial's own work counts too, so a flag is a reason to look and not proof of a disturbance. Flagged trials stay in the result.

**What the result can show.** A paired full run can show that one harness solves more of these 88 tasks on this model, if the lead is large: a true lead of 20 points is found about 9 times in 10, one of 10 points 1 in 3, one of 5 points 1 in 10. Too close to call does not mean equal.

**What it cannot show.**

- The shakedown says that the setup works, and which tasks to look at. awl was developed with those 20 tasks.
- Pi on picked tasks helps to find causes. The tasks were picked because awl failed them, so Pi can only look better there.
- One run next to Pi's published scores is not a paired comparison. Those are 75.0% on Terminal-Bench 2.1, the mean of two attempts at each task, and 67.8% on DeepSWE (95% interval 61.0 to 74.7), the mean of three. Ours is one attempt, and the board gives no results per task. Two equally good harnesses can lie about 9 points apart by luck.
- The board leaves a task without a verdict out of its count, but counts a time limit as a miss at once. Here an attempt whose time ran out and that the grader gave no verdict on is run once more first. `scores.md` gives two scores: a strict one, where every task without a verdict is not solved, and one counted the board's way. The second may be a little too high: the board also grades an attempt that ends on a reply its server cannot parse, and here a task on which that happens twice is left out.
- Here awl can start a server in its container and reach it on localhost. The board's Pi could not, on either benchmark: its sandbox blocks TCP to localhost while the agent works. On DeepSWE [19 tasks](tasks/deepswe-localhost.txt) may be touched by that, and `scores.md` gives awl's score without them too. On Terminal-Bench the number is not known, and there the board's Pi also reached the web only over HTTP and HTTPS through a filter, which a full run here has too.
- The board scans passing DeepSWE trials for code that fetches the fix while the grader is online. This lab does not.
- This is not the board's machine. It gives a task 16 GB of memory at least and runs four at a time. It also blocks the addresses where the benchmark's own sources lie. Here only a full run of Terminal-Bench 2.1 does: `records.py check` names every trial that asked for them.
- Nothing here holds for another model, other weights or another effort.

**Time.** About 2.5 to 4.5 hours for the 20 tasks, from what the 13-task lists [below](#task-lists) are estimated at. A full run takes at least 10 to 19 hours for one harness and twice that paired, since the longest tasks are not in those lists. All of this is an estimate: no run under this setup has finished yet, and a task that runs into its limit takes 2.5 times as long as before.

### Release check

awl alone on 14 tasks it was not developed with, one attempt each, under the setup above: the same proxy, relay, records, second try, disk and load rules. It asks whether a release is broken somewhere that the development tasks do not show.

```bash
COMMIT=$(git -C "$AWL_REPO" rev-parse RELEASE)          # all 40 digits
scripts/board_setup.py prepare                          # the datasets: 457 MB to download for Terminal-Bench 4.1, 900 MB on disk
scripts/release_check.py draw "$COMMIT"                 # prints the whole order and the drawn tasks
scripts/board_setup.py images TASK ...                  # the drawn ones, their graders' too: without this the download counts against a time limit
scripts/release_check.py oracle NAME                    # no model: does each task's own reference solution pass on this machine?
scripts/release_check.py replace TASK REASON            # only for one that failed in 2 oracle runs or got no verdict in 3, and only before the model has run
scripts/local-llm.sh check NAME BINARY "$COMMIT"
```

| Part | Eligible | Drawn | Time | Network |
| --- | ---: | ---: | --- | --- |
| [Terminal-Bench 4.1](tasks/release-terminal-bench-4.1.txt), the prebuilt release | 37 | 4 | the task's own limits, 8 hours for the agent | the agent is online |
| [SWE-bench Multilingual 1.0](tasks/release-swebench-multilingual.txt): C, C++, Java, PHP, Ruby | 169 | 2 per language | 2.5 times the task's limits, about 2 hours | the agent offline, the grader online |

**The draw.** The eligible tasks are sorted by the SHA-256 of `COMMIT/PART/TASK`, and the first ones are taken. So the release's commit chooses, nobody else, and anyone can repeat it. The two lists say what was left out and why. There is no second draw. A task is replaced by the next of its group only when its own reference solution was graded and failed in two separate runs of `oracle`, or when three runs of it gave no verdict. One run without a network is not enough. After any run of a model on any of the drawn tasks, whatever for, none is replaced. That is read from the records and the trials in this lab. The reason and the outcome of every `oracle` run are kept and stand in the rules. The draw lies in `scorecard/filled/draws/`.

**The two datasets.** `prepare` puts each in a git repository of its own under `cache/`, with a commit that is the same on every machine. Terminal-Bench 4.1 grades in a second container. Harbor gives it the same CPUs and memory and leaves our network file out. Some of its graders close their results folder to everyone but root, so `scripts/tb4_verifier.py` gives the folder to the host's user before the grade is read. An open folder is read as Harbor does. On a SWE-bench task all later git history is removed from `/testbed` before the agent starts, as in `/app` on DeepSWE. Its grader is held at Python 3.13, since on 3.15 it can crash and leave a 0 behind ([Harbor issue 3631](https://github.com/harbor-framework/harbor/issues/3631)).

**No verdict.** Nothing that the agent's code can cause may give it a second try, so in doubt a task counts as not solved. On SWE-bench a 0 is no verdict only when the end of the grader's log shows that the grading program never began: uv was missing, a download of uv's failed, or an import did. A crash while it reads the tests' output is a miss. On Terminal-Bench 4.1 every verdict stands, since its graders download nothing. On both, a grader that ran out of time or left no reward is a miss too. This holds for these two datasets alone.

**Published solutions.** On Terminal-Bench 4.1 the agent is online, and solutions of its tasks are published. Nothing here keeps awl from reading them. `scores.md` has a column for each task that names the benchmark's sources the agent asked for, and none of their text. It finds only names that it knows, so "no" is no proof. Read the trial before such a solve counts for anything.

**The result.** `scores.md` says for each dataset how many of its tasks were solved, which, and how long each took. It counts the attempts without a verdict and names each.

**What it cannot show.** How good awl is, or whether it is better than its last release: 14 tasks with one attempt each differ by several solves through luck alone, and another release draws other tasks. Nor anything about another harness or a board's score, since the 37 and the 169 tasks are chosen by what this machine and this model can run. Both datasets are public, so the model may have seen their tasks. SWE-bench's images are named by a tag and not by digest, so they can change.

### Before the first run under this setup

The tests stand in for Harbor, Docker and the model. These steps prove the real ones, on the machine with the model. From the third on they need the model slot.

```bash
export AWL_REPO=~/Dev/awl HLAB_PROXY_NAME=hlab-proxy-public
mise x -- tests/lint.sh && tests/run.py
python3 scripts/versus.py proof BINARY COMMIT --setup local-llm --harness awl pi --tasks tasks/smoke.txt   # writes, runs nothing
mkdir -p cache
HLAB_CTX=262144 scripts/proxy-up.sh default > cache/public.env
HLAB_ENV=$PWD/cache/public.env scripts/record-up.sh > cache/recorded-proof.env
set -a; source cache/recorded-proof.env; set +a
curl -fsS "$HLAB_PROXY/run/proof/v1/models"                    # must name 262144
python3 scripts/ab.py check scorecard/filled/proof.json
python3 scripts/ab.py run scorecard/filled/proof.json          # three small tasks with each harness
python3 scripts/records.py check scorecard/filled/proof.json   # nothing missing
python3 scripts/ab.py report scorecard/filled/proof.json       # no gaps, and no call at another effort
python3 scripts/side.py scorecard/filled/proof.json
scripts/web_filter.py list cache/web-filter.json               # the web filter of a full run: 264 rules
scripts/web-up.sh cache/web-filter.json >> cache/recorded-proof.env
set -a; source cache/recorded-proof.env; set +a
scripts/web_filter.py check                                    # refused, reached, reached, and nothing past it
scripts/web-up.sh --down
```

Then prove the second try. Write `proof2` in the same way, start it, and run `docker stop hlab-proxy-public` in another terminal during awl's first trial. `ab.py run` stops because the proxy does not answer. Then do it once more with the engine's container stopped and the proxy left running: `ab.py run` must wait and start `JOB-again` only when `docker start` has brought the engine back. After the first of the two, start proxy and relay again as above and repeat `ab.py run`: awl's trial must run again as `JOB-again`. Do the same during a trial of Pi. Both must appear in the report under the attempts that were thrown away.

## Targets from the public board, no inference

The bar is what the other harnesses score on the [public board](https://huggingface.co/spaces/harness-hub/harness-leaderboard), rung by rung. Fetch the [verdict archive](https://huggingface.co/buckets/harness-hub/harness-leaderboard/tree/results) once and keep your copy: the URL tracks the board, and the script accepts only the December 20 v0.1.20 snapshot, by SHA-256.

```bash
mkdir -p cache/board-v0.1.20
curl --fail --location --no-clobber https://huggingface.co/buckets/harness-hub/harness-leaderboard/resolve/results/trials.csv.gz -o cache/board-v0.1.20/trials.csv.gz
python3 scripts/board.py wide10 wide20 all --jobs awl=wide10-glimmer-awl-rc-fbc08cb awl=wide20-glimmer-awl-rc-fbc08cb pi=wide20-glimmer-pi-rc-fbc08cb
```

It prints a ladder of every model and effort, ordered by the best harness with full coverage, then the rung each local job clears and the next one. A local job is placed only on lists it covers completely. For Qwen4 and Inkling 2 Mini it adds the ceiling, token cost, and the overall score at 100/0, 70/30 (the board's default), 50/50 and 0/100. DeepSWE and the board headline are shown from public data alone.

Glimmer is another model, so a cleared rung is a passed bar and not proof that awl is the better harness. That takes the other harnesses on Glimmer. The best of 25 harnesses is also partly luck, and local lists have one attempt per task against the board's three. Token prices differ between models.

## Task lists

| List | Tasks | Use |
| --- | ---: | --- |
| smoke, focus4, wide10, wide20 | 3, 4, 10, 20 | development. Seen while tuning |
| confirm | 13 | the only list a higher solve rate may be claimed on |
| heldout | 13 | release candidates only, never to choose between changes |
| deepswe-sample | 8 | a first look at DeepSWE, 8 of its 108 scored tasks. Too few for a score |

`python3 scripts/split.py` prints how confirm and heldout were chosen: public verdicts and task metadata only, unseen by any awl experiment, no image tasks, agent timeout up to an hour, harness results that disagree, dealt evenly within each category from a fixed seed. Estimated GPU time per harness and attempt is 1.5 to 2.5 hours for confirm and 1.7 to 2.8 for heldout, from public trial times scaled by what wide10 and wide20 took here. Both work with `scripts/light.sh` and `scripts/wide10.sh` through `HLAB_STAGE`.

## DeepSWE sample

DeepSWE is half of the board's headline. `tasks/deepswe-sample.txt` holds 8 of its 108 scored tasks, with the rule that chose them (`python3 scripts/deepswe_sample.py` prints the table): two each in Go, Python and TypeScript, one in Rust and one in JavaScript, public pass rates from 29% to 82%. Every DeepSWE task has a 3-hour limit, so the rule looks at the public median time instead, at most an hour.

Prepare once, without the GPU: the pinned dataset, the images (about 2 GB to download and 8 GB unpacked) and the awl build as in [the awl instructions](prompts/harnesses/awl.md).

```bash
git clone https://github.com/datacurve-ai/deep-swe.git cache/deep-swe
git -C cache/deep-swe checkout 0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea
for t in $(grep -v '^#' tasks/deepswe-sample.txt); do
  docker pull "$(sed -n 's/^docker_image = "\(.*\)"/\1/p' "cache/deep-swe/tasks/$t/task.toml")"
done
```

Run it when the model slot is free. `HLAB_SHA` is the short commit of the build in `cache/`, and `AWL_REPO` a checkout whose adapter matches it:

```bash
HLAB_STAGE=deepswe-sample HLAB_SHA=COMMIT scripts/wide10.sh TAG awl
python3 scripts/progress.py TAG deepswe-sample    # in another terminal
```

Expect 1.5 to 3 hours for awl, one attempt per task. That is the public mean time of these tasks over Qwen4 high and Inkling 2 Mini max, 5.4 hours, times 0.24 to 0.51, what awl on Glimmer took of the public time on wide10 and wide20. The limit is 3 hours per task, so the worst case is a day. The output tokens of the public runs at Glimmer's measured speed give the same range. No task has run on Glimmer yet.

While the agent works, its container reaches the metering proxy and nothing else ([how, and the proof](tasks/deepswe.txt)). Compare harnesses on this list only with each other. A result is no board score.

## Experiment ledger

`scorecard/experiments.jsonl` holds one line per finished experiment and is only ever appended to. `add` applies the accept rule in the [skill](skills/agent-optimisation/SKILL.md) to the trials that `ab.py report` reads. A first success is recorded as `confirm`. Only a second trial of the same two builds and settings, on tasks the first did not use, can make the change `accepted`. A line names the lab's commit (`lab`) and the version each awl binary reported. That version is not proof of the source, since two different builds can report one commit; `patches` holds the hash of each arm's source file. Both trials are judged at one price, and `--verdict` can only make a verdict stricter.

```bash
python3 scripts/ledger.py add exp.json --hypothesis "What the change should do, and why"
python3 scripts/ledger.py add second.json --confirms NAME --hypothesis "The same on other tasks"   # NAME: the first line
python3 scripts/ledger.py show    # the table, and how close the climb is to a plateau
```

## Self-improvement loop

`scripts/climb.py` improves awl step by step. Three parties, and none can do another's job:

- The **supervisor**, a stronger hosted agent by default, reads the evidence, picks one lever, writes a brief and reviews the diff.
- The **worker**, the local model in awl, writes the change in a sandbox.
- **This lab** gates the change, runs the paired trials, applies the accept rule and writes the ledger. Neither model can change a verdict or the evaluator.

A step: evidence, brief, propose, gate, review, trial, decide, explain. A change that passes its trial gets a second one on other tasks (`--second-tasks`), and needs independent approval before becoming the next reference. The worker and the supervisor see no trials of those tasks. After every third one the whole stack is measured against the original control. That is one trial, so its best result is `confirm`; `climb.py confirm` can be the second. The loop never commits, pushes, opens a pull request or touches the model server.

**What leaves the machine.** A hosted supervisor receives awl's source and redacted logs of development trials, under your own account and its limits. Hidden tests, solutions and the confirm and held-out names are left out. Redaction works by pattern and can miss a secret of an unknown shape, so look at one evidence folder first.

Setup, from this folder. It runs only `--version` and `--help`, uses the tool's own sign-in, and never reads or asks for a key:

```bash
python3 scripts/climb.py setup                                          # what is installed
python3 scripts/climb.py setup --supervisor claude --send-evidence      # Claude Code
python3 scripts/climb.py setup --supervisor codex --send-evidence       # Codex, with a ChatGPT sign-in
python3 scripts/climb.py setup --supervisor antigravity --send-evidence # Gemini, with a Google sign-in
python3 scripts/climb.py setup --supervisor gemini --send-evidence      # Gemini CLI, paid API key or enterprise
python3 scripts/climb.py setup --supervisor interactive                 # your own agent, with prompts/climb.md
python3 scripts/climb.py setup --supervisor none                        # the local model alone
```

`--model` picks the supervisor's model. `--supervisor awl` uses awl with the hosted endpoint in `AWL_URL`. `--supervisor command --command '["prog", "{prompt}"]'` takes any program that prints its answer. The commands are in `scripts/supervisors.json`, with what was checked and what was not.

Then pin the reference with `init` and try a step without a model with `loop first --dry-run`, both [as above](#start-a-supervised-climb). `--patch FILE` puts changes on top of the base commit. `--binary FILE` must be what base and patch build to. The base must hold awl's commit c5da189 or a later one, whose adapter keeps the task text off the command line.

Run it:

```bash
python3 scripts/climb.py loop first --steps 1 --hours 6   # unattended; the same command goes on after an interruption
python3 scripts/climb.py status first                     # add --json to any command
touch climbs/first/STOP                                   # stops before the next phase
python3 scripts/climb.py confirm first                    # separate: the stack on the confirm list
```

In interactive mode, open your agent here and paste [prompts/climb.md](prompts/climb.md). `--lab DIR` at `init` points to another checkout that holds `jobs/`, `cache/` and `local.env`.

The loop stops after three rejected changes in a row, five candidates in a row that reached no trial, three setup failures in a row, or a stack that no longer beats the control. It writes a STATUS section to `climbs/first/PLAN.md`. Go on with `climb.py resume first --reason "..."`.

What holds the parties apart:

- The worker runs in bubblewrap without network, home folder or lab. It can write its source tree and its own state folder. A relay passes only the model list and chat completions, to its own request log.
- Builds and awl's tests run in a second box, also without network or lab.
- An unattended supervisor runs without this lab, awl's repository, the other visible folders of your home, saved agent sessions and Docker. It keeps its network and sign-in, and could read other hidden folders of your home.
- **In interactive mode climb.py cannot isolate your agent.** It could read the held-out names or the tests. The instructions forbid it, and the brief and the gate are checked for names. That catches a slip, not intent.
- Every step compares the hashes of scripts, task lists, tests, the pinned adapter and the chosen tasks with those from `init`. Updating the lab therefore means a new climb, started from the last accepted patch.

Supervisor calls are limited per step (`--max-calls`, 6) and logged in `climbs/first/supervisor.jsonl` with model, tokens and cost where the tool reports them. They are not part of awl's benchmark cost. The worker's use is in `worker.jsonl`.

Time on the model for the eight tasks above, from saved trials: about 35 minutes for 16 pairs. The second trial, only after a first success, takes at least as long: four of its eight tasks have not run here. Add up to 45 minutes per worker round (`--worker-minutes`), with at most three rounds. What has not run live yet is in [PLAN.md](PLAN.md).

## Live tool activity

Run `python3 scripts/live.py TAG wide20` in another terminal from this folder. Use `wide10` for W1. Add `--once` for a snapshot. The view refreshes every three seconds, reading session events, proxy timing and trial results. Docker process statistics show average CPU over the life of the busiest visible process. A long pause in replies may be a tool running. Pi and awl have structured event support. Raw command arguments, file contents and reasoning are omitted. Ctrl+C exits the viewer independently of the job.

### DeepSWE development climbs

Use a **new** climb with `init NAME --local --dataset deepswe --tasks FILE_A --second-tasks FILE_B --repeats 1` and the usual AWL checkout and base options. Supply two private, disjoint development lists, one identifier per line. No split is supplied. A feeds evidence. B is a second measurement only. Both exclude the protected confirm and held-out lists. DeepSWE refuses the separate `confirm` command.

Use the clean v1.1 pin in `tasks/deepswe.txt` under `cache/deep-swe`. The five exclusions there apply. The v1.0 board setup is incompatible. The evaluator covers both cohorts and gateway configuration. Harbor uses the offline sidecar with only the proxy allowed during the agent phase. See the network limitations in that file.

If 48 eligible tasks are available, consider 24 for development and 24 for the second stage, stratified by repository and language with related tasks grouped. This balances power and leaves about 72 minutes per eight-hour night at 8.5 minutes per arm. A reused second stage gives adaptive feedback through promotion. Reserve genuinely unseen tasks separately for final evaluation.

For solves-v2 scoring the lab rechecks the planned pair, binary, adapter, source patch, trajectory, result and proxy log. Missing or inconsistent deployment evidence invalidates the batch for promotion. The next look and second stage must match the same deployment and adapter. A gap is inconclusive. Preserve the original artifacts until review. This assumes a trusted lab and filesystem. Legacy scoring is for reproduction only.

A frozen non-DeepSWE confirmation advances one registered look per invocation. The saved predecessor and look counter are independent of development batches. Repeating a terminal command returns the stored result. DeepSWE never uses this command.

The local promotion review binds both cumulative evidence digests and checks them at publication. Legacy trials bind canonical ledger records instead. Approval needs a named test or specific invariant explaining coverage. The lab checks the response shape, not the truth of the explanation. The worker never receives second-stage measurements through history, even on request. Promotion outcomes still provide adaptive feedback, so a reused second stage remains development data.
