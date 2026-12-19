# Publishing

## Pull requests to the harness

One accepted candidate is one pull request to AstralDrift/awl.

- Commit in the candidate's worktree with awl's attribution hook installed (`tests/attribution.sh --install`). No co-author, generated-by or session lines.
- Base each pull request on the previous accepted candidate's branch, so each diff stays one lever. Say the order in the body.
- Never merge. The person merges.
- Rejected candidates get no pull request. Their evidence stays in `climbs/<name>/candidates/<n>/` and `lessons.jsonl`.

### Body template

```markdown
## Change
One lever: <lever>. <one sentence on what changed>.

## Why
<the tune-set failures it targets, by failure pattern, not by task name>

## Result (cell: <model>, <quant>, window <n>, effort <e>; proxy line attached)
| Split | Control A | Candidate | Control B | Paired diff vs A [95% CI] | Verdict |
| --- | --- | --- | --- | --- | --- |
| confirm (3 attempts) | | | | | |
| held-out (3 attempts) | | | | | |

Tokens per solved task: control <n>, candidate <n>. Wall clock: control <s>, candidate <s>.

## Checks
- T0: zig build check, zig build lint, tests/attribution.sh, arena/run.py t0: pass
- Integrity: <n> new passes read; <n> flagged
- Score tables: `scripts/score.py` output for every job (attached)

## Pins
awl base <sha>, candidate <sha>; recipe <id>, weights <revision>; Harbor 0.24.0;
Terminal-Bench 2.1 d49e28f; DeepSWE 0b9fabb.

## Not verified
<what this run could not show, e.g. no board model, light split only>
```

## Qualify

Before calling a build the best:

1. Build it from a clean worktree at the pull request's commit.
2. Run the full cell (`prompts/05-full-cell.md`) with three attempts.
3. A/B the clean build against the climb's best binary on the confirm split. They must tie.
4. Optional: run the cross-model check on one board model through awl's `TB_UPSTREAM=openrouter` with `TB_BUDGET` set.

## The leaderboard manifest

The board accepts a new harness as a pull request on the Space that adds `community/awl/manifest.json`. Contributors write no Python. The board's own code reads the manifest.

- Use schema 1, like `community/yohaku/manifest.json` on the Space. The fields that matter for awl:
  - `install.release`: the release URL and its sha256. awl's releases ship a static binary and `SHA256SUMS`.
  - `wire_api`: `openai-chat` or `openai-chat-reasoning-content`. Pick the one that matches how awl sends earlier reasoning.
  - `env`: `AWL_URL=<base_url>`, `AWL_MODEL=<model>`, `AWL_REASONING=<effort>`, `AWL_CTX=<context_window>`, `AWL_MAX_TOKENS=<max_output_tokens>`, `AWL_SANDBOX=off`.
  - `key_env`: `AWL_KEY`.
  - `run`: `<install>/awl --trust -p "$(cat <task_file>)"`, with output under `<logs>`.
  - `trajectory`: the board's converter list (`TRAJECTORIES` in `hlb/community.py`) has no awl format. awl needs an ATIF writer first, or the board must add a converter.
  - `settings`: all eleven records (context_window, output_limit, input_modalities, compaction, effort, sampling, disabled, tools, instructions, permissions, loop), each with a `source` path in awl's code.
- Validate it with the board's own checker in a clone of the Space: `hlb.community.check_schema(manifest, folder)`. Fix every error and read every note.
- Opening the pull request on the Space needs the person's approval. Never submit on your own.
