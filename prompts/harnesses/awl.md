# awl

The harness under test. It is not on the board. Harbor runs it through the adapter in the awl repository, `arena/harbor/awl_agent.py`, class `Awl`. The adapter uploads one static binary into the task container and runs `awl --trust -p INSTRUCTION`.

## Pin a build

A row names one awl commit. Build it from a clean worktree, never from a checkout with uncommitted changes:

```bash
AWL_REPO=~/Dev/awl
SHA=$(git -C "$AWL_REPO" rev-parse --short origin/main)   # or the commit under test
git -C "$AWL_REPO" worktree add --detach "/tmp/awl-pin-$SHA" "$SHA"
ZIG=$(cd "$AWL_REPO" && mise where zig)     # the checkout's pinned Zig; a new worktree is not mise-trusted
(cd "/tmp/awl-pin-$SHA" && PATH="$ZIG:$PATH" zig build -Doptimize=ReleaseSmall)
cp "/tmp/awl-pin-$SHA/zig-out/bin/awl" "$PWD/cache/awl-$SHA"
git -C "$AWL_REPO" worktree remove "/tmp/awl-pin-$SHA"
"$PWD/cache/awl-$SHA" --version
```

Write the commit and the printed version on the card.

## Run

Follow `prompts/run.md`, with these differences:

```bash
export PYTHONPATH=$AWL_REPO
export AWL_BIN=$PWD/cache/awl-$SHA
export AWL_TB_URL=$HLAB_PROXY/run/$JOB      # an IPv4 literal: awl in the container has no DNS
export AWL_TB_MODEL=$HLAB_MODEL
export AWL_REASONING=$HLAB_EFFORT
export AWL_MAX_TOKENS=0
```

```bash
-a arena.harbor.awl_agent:Awl
```

Leave out `-m` and `--effort`. The adapter does not read them. awl reads `AWL_REASONING`, and the proxy sets the same effort on every request anyway.

The adapter sends the dummy key `local`, and the proxy adds the real one. Without the proxy, every request gets HTTP 401.

The job name must start with `light-<cell>-awl`, `smoke-<cell>-awl` or `tb-<cell>-awl`, followed by `-$SHA` when you run more than one build in a cell.

## Settings, and why

- Window: awl reads it from `/v1/models`. The proxy reports the engine's `n_ctx_slot`, so do not set `AWL_CTX`.
- Reply limit: `AWL_MAX_TOKENS=0` sends no `max_tokens`. On this serve the longest reply is the whole window. For that case the board sends no limit and lets the server give the room left (Flint, Inkling 2 Mini). awl's shipped default, 65536, is a cap of its own, and the board replaces such caps with the model's longest reply.
- Sandbox: the adapter sets `AWL_SANDBOX=off`. The task container is the sandbox, and it has no bubblewrap.
- Compaction, tools, prompts and retries stay as the build ships them.
- Any other `AWL_*` variable on the host goes into the container. Unset stray ones before a job, and list any you set on purpose on the card.

## Trajectory

awl writes its session under `/logs/agent/state` (Harbor copies it to the trial's `agent/` folder) and its answer to `agent/answer.json` (`--output-format json`). An older adapter wrote `agent/answer.md` in its place, so records may hold either. The current adapter also writes ATIF `agent/trajectory.json`. The pinned builds b0041d3 and fbc08cb ran with an older adapter that does not. For those, check a passing trial for reads of `tests/`, `solution/` or an upstream fix by hand (`prompts/06-score.md`), and say on the card that the check was manual.
