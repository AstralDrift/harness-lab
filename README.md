# harness-lab

A coding agent is a model plus a harness: the program that gives the model its tools, its prompt and its memory. This lab makes one harness, [awl](https://github.com/AstralDrift/awl), solve the same tasks for fewer tokens without losing solves. The model stays the same, Muse Glimmer 1.5 on one graphics card. Each idea is one change to awl, measured against the version before it on the same Terminal-Bench tasks, and kept only if it wins twice, on different tasks.

## Result so far

As of 2026-12-23, over the nine experiments in the [ledger](scorecard/experiments.jsonl):

- **No gain is confirmed yet.** One change was accepted, under an older rule that asked for one trial: "start with the simplest solution" cost 27% less over 24 pairs, with 19 solves on both sides. On 13 other tasks it cost 144% more and solved 11 against 12, so it did not repeat. Today's rule would not have accepted it.
- Seven were rejected, that repeat among them. One has to run again, because its tasks never used the change.
- Against another harness there is one older run: 20 tasks, one attempt each. awl 0.3.0 solved 14 and Pi 16, and Pi cost 37% less per task. No newer awl has been compared.

One task's cost varies about threefold from run to run, so a dozen pairs show only a large effect. None of this is a leaderboard score. What comes next is in [PLAN.md](PLAN.md).

## Start a supervised climb

A stronger model supervises: it reads the evidence, picks an idea and reviews the change. The local model, working in awl, writes it. Scripts test it, run the trials and decide; neither model can change a verdict. A hosted supervisor receives awl's source and redacted logs, and `--send-evidence` is your consent to that.

You need the model served, the proxy, the dataset and Harbor 0.24.0 first: [serve](prompts/01-serve.md), [proxy](prompts/02-reachability.md), [dataset](prompts/run.md). Then, from this folder:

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

Read [operator rules](prompts/00-operator.md). Verify the [serve](prompts/01-serve.md), [proxy](prompts/02-reachability.md), [dataset and oracle](prompts/run.md) and [clean awl build](prompts/harnesses/awl.md). Use Harbor 0.24.0 installed via uv, Docker Compose, Bash, Git and Python 3.12 or newer. Harbor installs reference pins inside task containers.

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
- `scripts/` — proxy, runners, scorer, paired experiments, targets, task splits and ledger.
- `scorecard/experiments.jsonl` — the experiment ledger.
- `AGENTS.md` — what an agent working here must know. `CLAUDE.md` and `GEMINI.md` point to it.
- `skills/agent-optimisation/` — the climb procedure and its references.
- `PLAN.md` — what is not built yet.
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

Repeat a task in the list for more pairs. Each trial uses the next job number, from `first_job`. Pick a range no queued script will reach, because `check` only sees jobs already on disk. Run again after an interruption: finished trials are read from disk, and no job is run twice. Infrastructure gaps are left out with their pair. `env` takes only settings that reach awl and that the binary knows. Files such as `AWL_SYSTEM` are refused, because the adapter uploads only the binary. `check` also refuses another Harbor or dataset than the pinned ones, and an awl adapter that puts the task text on a command line ([why](PROTOCOL.md)). Harbor deletes a failed attempt before it retries; its logs are kept in `jobs/attempts/JOB/`.

The same report works on whole jobs of any harness:

```bash
python3 scripts/ab.py report --jobs awl=wide20-glimmer-awl-rc-fbc08cb pi=wide20-glimmer-pi-rc-fbc08cb --ref pi --tasks tasks/wide20.txt
```

Cost is in relative units, not dollars: 1,000 uncached input tokens cost 1, at in:cached:out = 0.15:0.03:0.5 (`--price` changes it). Overall N weights score by N% and cost by the rest, each against the best arm with full coverage.

## awl against another harness

`scripts/versus.py` writes such an experiment, with the rules that decide it: the tasks, the rounds, the main measure, what counts as a win and when it stops. They are fixed before the first trial. `ab.py` refuses to go on when they change, and gives a verdict only after the last round. Every round takes each task once per harness, one straight after the other. The lead changes from task to task, and on each task from round to round.

```bash
python3 scripts/versus.py rematch /path/awl COMMIT --first-job 500 --env AWL_CTX=128000 AWL_CTX_MODE=compact   # against Pi, wide20, 3 rounds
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

The pages are for learning how a harness works. Rule 7 of [PROTOCOL.md](PROTOCOL.md) holds: nothing from a task's tests or solution goes into awl or a prompt.

### The same on Qwen4

A second set, on the model of a public column. Serve the recipe in [01-serve-qwen4.md](prompts/01-serve-qwen4.md), then:

```bash
scripts/proxy-up.sh high > local.env && scripts/record-up.sh > cache/recorded.env
python3 scripts/versus.py rematch-qwen4 /path/awl COMMIT --first-job 700 --model qwen4-35b-a3b --effort high --env AWL_MAX_TOKENS=262144
python3 scripts/board.py --anchor scorecard/filled/rematch-qwen4.json
```

`AWL_MAX_TOKENS` is needed because this server cuts a reply at 32,768 tokens when the request names no limit, and Pi names one. The server reports no cached tokens, so the cost here counts all input as uncached and does not compare with the board. `--anchor` shows the public results for these tasks. Pi's public score minus its local one is what the smaller model and the local setup cost together. Added to awl's local score, that gives a range for awl on the public board. It is an estimate and not a score.

A second public reference is the [local model board](https://huggingface.co/spaces/OpenEvals/local-llm-leaderboard), read on December 23. It runs Pi on Terminal-Bench 2.1 with one attempt at each of 88 tasks:

| Model | Score % | 95% interval |
| --- | ---: | --- |
| Glimmer UD-Q4_K_XL | 73.9 | 64.5 to 83.2 |
| Qwen4 FP8 | 68.2 | 58.3 to 78.1 |
| Qwen4 GSQ-RCO IQ3_S, the weights of our recipe | 65.9 | 55.8 to 76.0 |

So the smaller Qwen4 costs about 2 points there, well inside the noise. The table gives no results per task, so it is a reference for the whole benchmark and not for our 20 tasks. Its setup is another one too: Pi 1.10.0, 2.5 times the time limits, a 262,144-token window, default effort, four trials at once and llama.cpp.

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

A step: evidence, brief, propose, gate, review, trial, decide, explain. A change that passes its trial gets a second one on other tasks (`--second-tasks`), and only then is it accepted and the reference of the next step. The worker and the supervisor see no trials of those tasks. After every third one the whole stack is measured against the original control. That is one trial, so its best result is `confirm`; `climb.py confirm` can be the second. The loop never commits, pushes, opens a pull request or touches the model server.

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
