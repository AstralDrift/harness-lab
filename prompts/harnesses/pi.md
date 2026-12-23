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

This leaves Pi without the window and the reply limit. Harbor writes neither into `models.json`, and Pi 1.2.0 then assumes 128000 and 16384 tokens. It summarises near 111600 tokens and caps each reply, although the server holds 524288. Write that on the scorecard.

`scripts/pi_agent.py` tells Pi both, as someone who sets up Pi with care would. `scripts/versus.py` uses it for every comparison with awl. Pi then summarises near 507900 tokens, and a reply may fill the room that is left. Its summary setting itself stays as shipped. The adapter also hands Pi the task text through a file.
