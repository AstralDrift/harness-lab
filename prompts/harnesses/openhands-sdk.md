# OpenHands SDK

Board pin 1.62.0. Harbor agent `openhands-sdk`. Not on the host PATH on 2026-12-19.

Follow `prompts/run.md`. Add:

```bash
-a openhands-sdk \
--effort xhigh \
--ak version=1.62.0
```

Leave `load_skills` at its default, true. Do not set `max_iterations`. Do not set `temperature`. The server recipe already sets temperature 1.0, and a client temperature would override it.

The schema's `reasoning_effort` is a free string, so `xhigh` is valid here.
