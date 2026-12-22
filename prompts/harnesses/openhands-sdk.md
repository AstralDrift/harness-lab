# OpenHands SDK

Board pin 1.62.0. Harbor agent `openhands-sdk`. Not on the host PATH on 2026-12-19.

Not comparable with the board yet. Harbor 0.24.0's adapter builds a bare agent: no condenser, no context window, skills loaded. The board runs its own `hlb/data/openhands_run.py` (Space revision d1d38b5) with a locked dependency list. That runner has the summarizing condenser and no skills, sets `max_input_tokens`, declares effort support, and sends earlier reasoning back. A board-equivalent run needs that runner in a local adapter.

Open fault: in job light-glimmer-openhands-sdk-r1 all 45 requests ended in status 599. The proxy got no reply from the gateway. When the slot is free, replay the saved request with and without the client's headers before spending a trial.

Harbor's own adapter, for diagnosis only. Follow `prompts/run.md`. Add:

```bash
-a openhands-sdk \
--effort xhigh \
--ak version=1.62.0 \
--ae LLM_API_KEY=local \
--ae LLM_BASE_URL="$HLAB_PROXY/run/$JOB/v1"
```

Without the two variables the agent stops before its first request. Do not set `max_iterations`. Do not set `temperature`. The server recipe already sets temperature 1.0, and a client temperature would override it.

The schema's `reasoning_effort` is a free string, so `xhigh` is valid here.
