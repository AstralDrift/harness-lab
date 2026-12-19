# Hermes

Board pin v0.22.1. Harbor agent `hermes`. Host install on 2026-12-19 was v0.22.6+488.g74b2ed6 from a git checkout. The bench uses Harbor's installer, which runs the upstream install script with `--branch`.

Follow `prompts/run.md`. Add:

```bash
-a hermes \
--effort xhigh \
--ak version=v0.22.1
```

Hermes forwards `OPENAI_BASE_URL` only when the provider is `openai` and `OPENAI_API_KEY` is set. It does not read `OPENAI_API_BASE`. `prompts/run.md` exports both variables for every job, so the other harnesses still work.

Do not pass `max_turns`. Harbor's Hermes config leaves the turn cap unset unless you pass one. An older Harbor default of 90 turns is gone in 0.24.0. Confirm the written config in the trial has no `max_turns` before you trust the score.

The schema has no reasoning-effort field of its own. `--effort xhigh` still lands in agent kwargs. If the trial config shows Hermes ignored it, the server default remains `xhigh` because the recipe does not override the template default. Record which of the two happened.

Leave Hermes web search as the install ships it.
