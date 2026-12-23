# Shared Harbor command

Harbor 0.24.0. Flags checked against `harbor run --help` on 2026-12-19.

```bash
cd ~/Dev/harness-lab
set -a
source ./local.env      # written by scripts/proxy-up.sh (02-reachability.md)
set +a
JOB=...                 # from the table below
export OPENAI_BASE_URL=$HLAB_PROXY/run/$JOB/v1 OPENAI_API_BASE=$HLAB_PROXY/run/$JOB/v1

harbor run \
  --job-name "$JOB" \
  --jobs-dir "$PWD/jobs" \
  -p DATASET \
  -a AGENT \
  -m MODEL \
  --effort EFFORT \
  -n 1 \
  -k ATTEMPTS \
  -r 2 \
  -e docker \
  --extra-docker-compose "$PWD/cache/gateway-net.yaml" \
  --yes \
  AGENT_FLAGS \
  TASK_FLAGS
```

The job name is also the proxy's log name: `jobs/proxy/$JOB.jsonl`. Never reuse a job name.

Print the resolved config before the first real job of a day:

```bash
# same flags, plus:
  --print-config
```

`--print-config` exits without starting trials. Read the agent kwargs, the dataset path, `n_concurrent_trials`, and `n_attempts`. `n_concurrent_trials` must be 1.

## Substitutions

| Token | Smoke | Light | Full Terminal-Bench cell |
| --- | --- | --- | --- |
| `JOB` | `smoke-<cell>-<agent>` | `light-<cell>-<agent>` | `tb-<cell>-<agent>` |
| `DATASET` | `$PWD/cache/terminal-bench-2-1/tasks` | same, or the slice you named | same |
| `ATTEMPTS` | 1 | 1 | 3 |
| `MODEL` | `openai/muse-glimmer-1.5` | same for the whole cell | same for the whole cell |
| `EFFORT` | `xhigh`; goose as its prompt says | same | same |
| `TASK_FLAGS` | one `-i` per line in `tasks/smoke.txt` | the light list | `-x qemu-startup -x qemu-alpine-ssh` plus vision excludes |

`AGENT` and `AGENT_FLAGS` come from the harness file.

DeepSWE uses `-p $PWD/cache/deep-swe/tasks` and a job name `deepswe-<cell>-<agent>`. Read the network note in `tasks/deepswe.txt` first: offline tasks need `cache/offline-net.yaml` and `--allow-agent-host`, not the overlay above. For the sample of 8 tasks, `scripts/light.sh` does this (README.md, "DeepSWE sample").

## Dataset clone

Terminal-Bench, once:

```bash
git clone https://github.com/harbor-framework/terminal-bench-2-1.git \
  "$PWD/cache/terminal-bench-2-1"
git -C "$PWD/cache/terminal-bench-2-1" checkout \
  d49e28f1e4ddd13d289e85a5f312a66750951932
```

DeepSWE, once, and only when a stage asks for it:

```bash
git clone https://github.com/datacurve-ai/deep-swe.git "$PWD/cache/deep-swe"
git -C "$PWD/cache/deep-swe" checkout 0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea
```

Record `git rev-parse HEAD` on the scorecard. A clone that is not on that commit is a different benchmark.

## Oracle, before the first agent

Oracle grades one task with the reference solution. It does not call the model.

```bash
harbor run \
  --job-name oracle-fix-git \
  --jobs-dir "$PWD/jobs" \
  -p "$PWD/cache/terminal-bench-2-1/tasks/fix-git" \
  -a oracle \
  -n 1 -k 1 \
  -e docker \
  --yes
```

A reward of 1 means Docker can build and grade. A reward of 0 means fix the task image before blaming a harness. Do not open `solution/` while you debug a harness. Oracle is allowed to use it. You are not, once the agent stage starts.

## Retry

`-r 2` retries twice. Harbor's default exclude list already includes `AgentTimeoutError`, `VerifierTimeoutError`, and the reward-file errors. Do not pass `--retry-exclude` unless you are adding a name. Do not pass an empty exclude list.

After a retry, the job log names the exception. An `AgentTimeoutError` that was retried means the exclude list was cleared. That job is invalid.

## Context the harness must see

Say `$HLAB_CTX`: the `n_ctx_slot` the engine loaded (524288 on 2026-12-19). The proxy's `/v1/models` reports the same number, so a harness that reads the window from the server gets it right. Do not use the gateway's `max_model_len`, which is the trained window. The harness files that have a field for it already include the flag. For the others, read the trial's config inside `jobs/` after smoke. If the harness assumed a smaller window, write the number it assumed on the scorecard and keep the trial. Do not patch Harbor from this project.
