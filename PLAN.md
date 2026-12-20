# Plan

What is not built yet, and why. What is built is in the code, `tests/`, and the prompts.

## Order of work

1. All four smoke jobs passed. See scorecard/smoke-glimmer-s1.md.
2. Keep awl b0041d3 as the frozen control for the first wider comparison.
3. Freeze a wider split before tuning. Keep Glimmer fixed.

Every step that sends a completion waits until the person says the model is free.

## The climb runner (`scripts/climb`, not built)

`skills/agent-optimisation/SKILL.md` is complete as a procedure an agent can follow by hand. The runner automates it:

- `init NAME`: write `climbs/NAME/split.json` from the cell's task lists with a fixed seed. Check the GPU owner as `prompts/00-operator.md` says.
- `step NAME`: run awl in a worktree of the awl repository to propose one change, then filter the diff. Run T0 and the tiers, score with `scripts/score.py --ref`, apply the accept rule, and write the verdict, `lessons.jsonl` and `PLAN.md`.
- `loop NAME`: repeat `step` detached (`setsid nohup`), holding a GPU lock, until a plateau.
- `pr NAME N`: commit with awl's attribution hook, then `gh pr create` with the body in `references/publishing.md`. Each pull request stacks on the previous accepted one. Never merge.
- `qualify NAME`: clean build, T4, then an A/B against the best binary.
- `manifest`: render `community/awl/manifest.json` and run the board's `check_schema` on it.

The runner waits for the light table. Its accept rule needs a measured flip rate and a ceiling, and neither exists before that table.

## Found while building this, for the awl repository

- `arena/tb.sh` takes the window from the gateway's `/v1/models`. On Glimmer that is 1,048,576, the trained window. The engine loaded 524,288. Every harness run by `tb.sh` on Glimmer is told a window twice the real one. `scripts/proxy-up.sh` reads the engine log instead.
- `arena/harbor/awl_agent.py` hard-codes `AWL_KEY=local`, so awl in Harbor only works behind a proxy that adds the key. That is fine here. Note it in the adapter's docstring.
- awl writes no ATIF trajectory, so the board's `atif-scan` cannot check it. The leaderboard manifest needs ATIF, or a converter on the board's side.
