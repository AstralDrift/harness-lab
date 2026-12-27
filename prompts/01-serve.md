# Serve

Current climb profile: Muse Glimmer 1.5, one slot, `--ctx-size 262144 -ctk f16 -ctv f16`. Verify the running configuration before a climb. Do not restart an active server. Preserve sampling settings across arms.

## Historical setup from December 19

The recipe and commands below describe the earlier profile. Do not use them for current climbs.

- Recipe id: `muse-glimmer-1.5-30b.llamacpp.512k.rtx-4090-24gb`
- Served name: `muse-glimmer-1.5`
- Weights: `Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf`
- Revision: `916bf4e6737f6e99751310a7d4c569f21da516aa`
- Draft: `dflash-Muse-Glimmer-1.5-30B-INT4-Q4_K.gguf` with `--spec-type draft-dflash2` and `--spec-draft-n-max 15`
- Flags in the recipe: `--jinja`, `--fit off`, `-ngl 999`, `-fa on`, `--parallel 1`, `--ctx-size 524288`, `-ctk q4_1`, `-ctv q4_1`, `--temp 1.0`, `--top-p 0.95`, `--top-k 64`
- Vision: off. Do not add `--mmproj` for this baseline.

## When the recipe is already ready

Read status and config. Copy `port` onto the scorecard. The 2026-12-19 ready port was 12434, bound as `127.0.0.1:12434->12434/tcp`.

Confirm the loaded slot from the engine log, without sending a completion:

```bash
docker logs omarchy-local-ai-muse-glimmer-1.5-30b.llamacpp.512k.rtx-4090-24gb-engine 2>&1 \
  | rg -m 5 'n_ctx_slot|draft-dflash|listening on'
```

The 2026-12-19 line was `n_slots = 1, n_ctx_slot = 524288`. If the new line differs, the scorecard uses the new line. Tell every harness that context window.

Do not send a chat completion while another session is using the slot.

## When the recipe is stopped

Start it from Local AI as that recipe, on `nvidia:0`, and wait until `status.json` says `ready`. Do not start a second copy with a hand-written `llama-server` command while the recipe container exists. Do not raise context above what the recipe loaded.

If the start OOMs, stop. Record the error text. A smaller context is a different cell, and it needs its own scorecard. Do not quietly retry at 32768 and compare those trials with a 524288 cell.

## Key

The gateway key file is `~/.local/state/omarchy/local-ai/gateway.key`. The proxy mounts it read-only and adds it to each request (`02-reachability.md`). It is not in `local.env`. Do not print the key. Do not write it into a Harbor config file.

## Facts to copy onto the scorecard before the first trial

- Date and `status.json` `at` timestamp
- Port
- `n_ctx_slot` from the engine log
- Draft line
- Vision off
- Recipe id and weight revision
