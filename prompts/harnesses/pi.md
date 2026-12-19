# Pi

Board pin 1.2.0. Harbor agent `pi`. Host binary on 2026-12-19 was 1.9.1. Harbor installs 1.2.0 in the container.

Follow `prompts/run.md`. Add:

```bash
-a pi \
--effort xhigh \
--ak version=1.2.0 \
--ak model_api=openai-completions
```

`model_api` is required. Harbor writes it into Pi's `models.json` as the custom provider api, and it refuses a custom base URL without it. `openai-completions` is the api name Pi uses for an OpenAI-compatible server.

`--effort xhigh` maps to Pi's `thinking`. Harbor adds a `thinkingLevelMap` for `xhigh`, so the request keeps the word `xhigh`. Glimmer's template accepts `xhigh`.

Do not pass `max_turns`.

After the smoke trial, open the `models.json` Harbor wrote in the trial and record `contextWindow` if it is present. The loaded server slot is 524288. If Pi's file shows another window, write that number on the scorecard and keep the trial.
