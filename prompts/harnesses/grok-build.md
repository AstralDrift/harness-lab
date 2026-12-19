# Grok Build

Second wave. Board pin 1.0.77. Harbor agent `grok-build`. Host grok on 2026-12-19 was 1.0.106.

Harbor's built-in `openai/` provider writes `api_backend = responses` and `base_url = https://api.openai.com/v1`. This server speaks Chat Completions on the local URL. The override below is the whole reason this harness is second wave. The scorecard says the override was applied.

Follow `prompts/run.md`. Add:

```bash
-a grok-build \
--effort xhigh \
--ak version=1.0.77 \
--ak grok_config='{"model":{"muse-glimmer-1.5":{"name":"muse-glimmer-1.5","model":"muse-glimmer-1.5","base_url":"URL","env_key":"OPENAI_API_KEY","api_backend":"chat_completions"}}}'
```

Replace `URL` with this job's `OPENAI_BASE_URL` (`$HLAB_PROXY/run/$JOB/v1`, `prompts/run.md`), including the `/v1` suffix. Do not put the key in the JSON. `env_key` tells grok to read `OPENAI_API_KEY`.

Harbor deep-merges `grok_config` after the default openai block. Confirm the written `~/.grok/config.toml` inside the trial contains `chat_completions` and the local URL. If it still says `responses` or `api.openai.com`, the trial is invalid.

Leave `disable_web_search` unset. Harbor's default is true.

Both local serves are text only. Grok Build's file reader tells the model it shows image files as images, and in one-task mode it sends every image it opens, including to a text-only model. The board's Flint server drops those images. Ripple refuses the request, and Grok Build then ends the attempt. If a local trial dies on an image part, that is this issue. Do not strip the image out of Grok to keep the attempt alive.

Do not set `max_turns`.
