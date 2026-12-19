# OpenClaw

Board pin 2026.11.1. Harbor agent `openclaw`. Not on the host PATH on 2026-12-19.

Follow `prompts/run.md`. Add:

```bash
-a openclaw \
--effort EFFORT \
--ak version=2026.11.1
```

`EFFORT` is `xhigh` on the Glimmer cell and `high` on the Qwen4 cell, from `prompts/run.md`.

Harbor's OpenClaw comment says an `openai/...` model reads `OPENAI_BASE_URL`. Keep the model flag as `openai/<served name>` for the cell.

Leave `disable_web_search` unset. The default is false. Hermes is the harness whose keyless web search the board leaves on. OpenClaw's web tool is a separate fact. If the trial log shows it calling a vendor search API, record that and do not hand it a key.

The board's method says OpenClaw asks for at most 8,192 tokens per reply when it is not told the model's longest reply, even though its documentation says it then sends no limit. Stock Harbor 0.24.0 has no context or reply field on this agent. After the first model call, read `max_tokens`. If it is 8192, write "OpenClaw reply cap 8192" on the card. Pass a longer limit through `--ak openclaw_config=...` only when that call's own config shows the key. Do not guess the key.

The board's current OpenClaw cells resend the model's earlier reasoning to a custom OpenAI endpoint. As shipped, OpenClaw does that only for providers it recognizes. Stock Harbor does not add the setting. A local trial matches the shipped behavior. Write "reasoning not resent" on the card unless the request log shows `reasoning_content` going back on later calls.

`thinking` is a free string. On the Glimmer cell, `xhigh`. On the Qwen4 cell, `high`. If the trial errors on that word, stop and record the accepted values. Do not substitute another level without writing it on the card. The board's Inkling note is that OpenClaw refuses `max` and asks for `ultra`, and their proxy still sends `max`. Our proxy also replaces `reasoning_effort` with the cell's effort on every call, so check the proxy log: the word OpenClaw sends only matters if the trial errors before a request leaves it.

If the version pin is not a tag the installer accepts, stop that harness. The install error is the result for OpenClaw until the pin string is corrected in `HARNESSES.md`.
