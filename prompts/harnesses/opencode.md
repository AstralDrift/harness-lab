# OpenCode

Board pin 2.2.6. Not runnable yet: it needs a small adapter.

Harbor 0.24.0's `opencode` agent installs `opencode-ai`, which serves 1.x on npm, so `--ak version=2.2.6` fails with ETARGET. OpenCode 2 is the npm package `@opencode/cli`. The board subclasses Harbor's agent (`HFOpenCode` in `hlb/harbor_ext/agents.py` and `_opencode` in `hlb/wiring.py`, Space revision d1d38b5). A local subclass like `scripts/oppi_agent.py` has to do the same:

- Install `@opencode/cli@2.2.6`, and strip `opencode v` from the version output.
- Run `opencode run --model=huggingface/muse-glimmer-1.5 --format=json --thinking --auto -- TASK`. `--model` goes after `run`, and `--auto` replaces the 1.x permission flag.
- Write the 2.x config: key `providers`, not `provider`, with a `huggingface` provider of package `@opencode/ai/providers/openai-compatible` and `settings.baseURL` at the proxy.
- On the model entry set `settings.reasoningEffort` xhigh, `limit.context` 524288, `limit.output` and `capabilities.input` `["text"]`. Without the limits it does not plan compaction for the real window. Without the capability it assumes images.
- Set `websearch` to false and deny `experimental_image_generate`, as the board does.

The board gives `limit.output` the model's longest reply. This serve has no separate limit, so choose the number once and write it on the card. OpenCode caps itself at 256,000.
