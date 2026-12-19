# mini-swe-agent

Board pin 2.4.6. Harbor agent `mini-swe-agent`. The host binary on 2026-12-19 was 2.4.6. Still pass the pin so the container does not float.

The board's `harnesses.json` says effort is set through mini-swe-agent's `model_kwargs` on Chat Completions, because Harbor's effort option would switch it to the Responses API. Harbor 0.24.0 on this machine does that whenever the model name starts with `openai/` and `reasoning_effort` is set: it adds `model_class=litellm_response`. This server speaks Chat Completions. Do not pass `--effort` or `--ak reasoning_effort`.

Follow `prompts/run.md`. Add, for the Glimmer cell:

```bash
-a mini-swe-agent \
--ak version=2.4.6 \
--ak config='{"model":{"model_kwargs":{"reasoning_effort":"xhigh"}}}' \
--ak litellm_model_registry='{"muse-glimmer-1.5":{"max_input_tokens":524288,"litellm_provider":"openai","supports_reasoning":true}}'
```

For the Qwen4 cell, use `high` in that config and the Qwen4 context from `01-serve-qwen4.md` in the registry, under the key `qwen4-35b-a3b`.

Replace 524288 if `01-serve.md` read a different `n_ctx_slot`. `supports_reasoning` is there so LiteLLM does not drop `reasoning_effort` for a model it does not know. After the trial, confirm the request log still says chat completions. If it says responses, the trial is invalid.

Do not set `max_tokens`. Do not set `cost_limit`. Harbor's default `cost_limit` is `0`, and mini-swe-agent treats a limit of 0 as disabled (`0 < cost_limit` is the check in the installed 2.4.6 package). The board's own command also passes `--cost-limit 0`.

If the registry JSON is rejected, stop and record the error. Do not drop the context number and continue in silence.
