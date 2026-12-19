# OpenCode

Board pin 2.2.6. Harbor agent `opencode`. Host binary on 2026-12-19 was 2.5.1.

Follow `prompts/run.md`. Add:

```bash
-a opencode \
--effort xhigh \
--ak version=2.2.6
```

Harbor registers the `openai` provider and sets `options.baseURL` from `OPENAI_BASE_URL`. The model flag stays `openai/muse-glimmer-1.5`.

Pass `--ak disable_web_search=true`. The board turns OpenCode's web search off because the first search asks which search service to use, and `opencode run` cannot answer, so the trial ends in an error. That is a recorded deviation, not a change of OpenCode's other tools.

OpenCode's schema has no context-window field. After smoke, record whatever context the trial config shows.
