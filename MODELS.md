# Models

The board's "Models across harnesses" view is one row per model at one effort, scored on the same 25 harnesses. The median is the median harness, not a single-harness score. Spread is the distance from the first quartile to the third quartile of those harness scores.

From the chart captured 2026-12-19:

| Place | Model and effort | Median | Worst | Spread | Full-run cost | Median harness cost |
| --- | --- | --- | --- | --- | --- | --- |
| =1 | DeepSeek-V4.1-Flash high | 68.4% | 61.7% | 4.3 | $1,158 | $43 |
| =1 | DeepSeek-V4.1-Flash low | 67.8% | 59.9% | 4.5 | $890 | $34 |
| 3 | GLM-5.3-Flash high | 63.1% | 50.6% | 4.0 | $3,068 | $113 |
| =4 | Qwen4 35B-A3B high | 58.0% | 48.1% | 2.3 | $549 | $20 |
| =4 | GLM-5.3-Flash low | 56.7% | 43.4% | 4.2 | $1,798 | $71 |
| 6 | Inkling 2 Mini max | 43.6% | 12.6% | 7.5 | $1,368 | $56 |
| 7 | Flint | 24.0% | 3.4% | 3.8 | $4,062 | $138 |

DeepSeek high and low share first place: the board cannot separate their medians. Inkling is the row where the harness matters most. The chart text says Mistral Vibe scores 31.0 points below Inkling's median. Qwen4's spread is 2.3, the tightest row on the chart, so harness choice moves Qwen4 less than it moves Inkling.

Glimmer is not on that chart.

## Two local cells

A cell is one model, one effort, one serve, every harness. Means stay inside the cell. A Glimmer score and a Qwen4 score are two columns. They are never averaged.

The Glimmer cell answers which harness to run for the stronger coder. The Qwen4 cell answers whether that order holds on the fast model, and it is the only local cell that sits next to a row on the chart. The board's Qwen4 row is high effort, FP8, SGLang, context 1,048,576, on one RTX PRO 6000. The local cell is below.

## Glimmer cell

- Recipe `muse-glimmer-1.5-30b.llamacpp.512k.rtx-4090-24gb`
- Harbor model `openai/muse-glimmer-1.5`
- Effort `xhigh`
- Serve prompt: `prompts/01-serve.md`
- Quant: official INT4 Q4_K, revision `916bf4e6737f6e99751310a7d4c569f21da516aa`
- Context: the loaded `n_ctx_slot`. The 2026-12-19 engine log said 524288.

## Qwen4 cell

- Recipe `qwen4-35b-a3b-gsq-iq3s.qwen4fast.256k.rtx-4090-24gb`
- Harbor model `openai/qwen4-35b-a3b`
- Effort `high`. On the board this is the model's default, and the proxy sends `high` on every call. The official row is FP8 weights, SGLang, commit `7e689cc`, one RTX PRO 6000, context 1,048,576. Meta's own Glimmer-versus-Qwen4 table used `xhigh` for Qwen4. This cell uses `high` so it lines up with the chart. A later `xhigh` run is a different cell.
- Serve prompt: `prompts/01-serve-qwen4.md`
- Quant: GSQ-RCO IQ3_S, weights revision `44ffdcf79f095f919c39039aec829d7591813fe9`, engine `qwen4_fast`, `--max-seq 262144`, int8 KV, DFlash2
- Other Qwen4 recipes on this machine (plain llama.cpp, Swift llama.cpp) are different serves. They do not enter this cell.

## Coding, from published numbers

These are not the harness leaderboard. They are the comparisons that exist for Glimmer 1.5 against Qwen4-35B-A3B.

Meta's launch table, Glimmer at `xhigh`, Qwen4 at `xhigh`, DeepSWE v1.1 with mini-swe-agent and four attempts: Glimmer 74.1, Qwen4 63.0. That protocol is Meta's, not the board's three-attempt multi-harness score.

Artificial Analysis v5.1, independent, reported 18 December 2026: Intelligence Index 31 versus 24. Terminal-Bench 4.1 about 34.8% versus 21.2%. FrontierCode-AA 2.0 26.2 versus 16.1. Terminal-Bench 4.1 is a different benchmark from the board's Terminal-Bench 2.1.

AA-Omniscience v1.1 goes the other way: Qwen4 2.0, Glimmer −5.9. Glimmer is the stronger agent and coder in those tables, and the weaker model on that factual index.

## Speed on this card

Usage logs under `~/.local/state/omarchy/local-ai/usage/`, read 2026-12-19. Decode is completion tokens divided by (total ms minus time to first token), for rows with at least 200 completion tokens and a generation interval longer than 50 ms.

| Serve | Rows | Samples | Median | 90th percentile |
| --- | --- | --- | --- | --- |
| Qwen4 IQ3_S `qwen4_fast` | 39474 | 21138 | 450 tok/s | 578 tok/s |
| Glimmer 1.5 Q4 | 1586 | 113 | 141 tok/s | 282 tok/s |

A "nearly 600 tok/s" figure matches the fast tail of the Qwen4 log. The median of that log is 450. Glimmer's sample is smaller. One model on the GPU, so the cells run one after the other.
