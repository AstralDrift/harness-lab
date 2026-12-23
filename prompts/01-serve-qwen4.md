> The active benchmark uses Muse Glimmer. This recipe is for the second set of a harness comparison (README.md, "The same on Qwen4").

# Serve Qwen4

Use this file only for that. The Glimmer cell stays on `01-serve.md`. One model is loaded at a time.

Recipe: `qwen4-35b-a3b-gsq-iq3s.qwen4fast.256k.rtx-4090-24gb`

- Served name: `qwen4-35b-a3b`
- Harbor model: `openai/qwen4-35b-a3b`
- Weights: `Qwen4-35B-A3B-GSQ-RCO-IQ3_S`, revision `44ffdcf79f095f919c39039aec829d7591813fe9`
- Engine: `qwen4_fast`, DFlash2, int8 KV, `--max-seq 262144`
- Vision: off
- Effort for this cell: `high`

## When it is not the running model

Read `status.json` for whichever deploy is ready. If Glimmer is ready and a session is using it, leave that session alone. Start this recipe only when the card is free. Wait until this recipe's `status.json` says `ready`. Copy its port onto the scorecard.

Run `scripts/proxy-up.sh high > local.env` again (`02-reachability.md`). The proxy must name `qwen4-35b-a3b` and the Qwen4 window. A job that ran through a proxy started for the other model is invalid.

## Context

The recipe's context is 262144. The board serves this model at 1,048,576. The scorecard says 262144 unless the running server reports a different limit. Tell harnesses the number the server reports.

Pass `--effort high` in place of `--effort xhigh` on every harness command. Goose stays at `max` only if `high` is rejected; if goose accepts `high`, use `high`, and write which one ran.

## What this cell is for

Same tasks, same harness pins, same attempt count as the Glimmer cell that just finished. The comparison inside the cell is the harness. The comparison with the board is the shape of this row: Qwen4 35B-A3B at high effort, median 58.0% across 25 harnesses on the 2026-12-19 chart. This cell's quant, context, sandbox, and harness subset differ, so its mean is not that 58.0%.
