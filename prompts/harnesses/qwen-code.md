# Qwen Code

Board pin 0.25.2. Harbor agent `qwen-coder`. Not on the host PATH on 2026-12-19.

Follow `prompts/run.md`. Add:

```bash
-a qwen-coder \
--effort xhigh \
--ak version=0.25.2
```

Harbor's Qwen Code agent reads `OPENAI_BASE_URL` and `OPENAI_API_KEY` and passes the base URL on the CLI. The schema also has `base_url` and `api_key` kwargs. Prefer the environment `prompts/run.md` exports. Pass `--ak base_url=...` only when the trial log shows the environment was ignored, and use the same URL.

Do not put the API key in `--ak`.
