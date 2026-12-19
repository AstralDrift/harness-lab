# Second wave

These Harbor agents exist in 0.24.0. They do not join the first-wave mean until the condition in the section is true. A trial you run anyway is labeled second wave.

Shared flags are in `prompts/run.md`. Model stays `openai/muse-glimmer-1.5`. Effort stays `xhigh` unless the section says otherwise.

## Codex

Board pin 0.162.1. Harbor agent `codex`. Host on 2026-12-19 was 0.177.3.

Codex speaks the Responses API. Before any Codex trial, and only when the Glimmer slot is free of other sessions, request `GET` on the local URL's `/responses` path or read the server's route list from its docs. A missing route means Codex waits.

When the route answers:

```bash
-a codex \
--effort xhigh \
--ak version=0.162.1 \
--ak web_search=disabled
```

Harbor reads `OPENAI_BASE_URL` into Codex config. Confirm the trial config's base URL is the local one.

## Claude Code

Board pin 2.1.300. Harbor agent `claude-code`. Host on 2026-12-19 was 2.1.346.

Claude Code speaks Anthropic Messages. This llama-server recipe serves Chat Completions. Do not put a translation proxy in this project. Claude Code waits until a proxy exists outside this directory and `ANTHROPIC_BASE_URL` points at it. Then:

```bash
-a claude-code \
--effort xhigh \
--ak version=2.1.300
```

Permission mode already defaults to `bypassPermissions` in this Harbor. Leave it.

## Mistral Vibe

Board pin 3.1.2. Harbor agent `vibe`.

```bash
-a vibe \
--effort xhigh \
--ak version=3.1.2 \
--ak backend=generic
```

Do not pass `temperature`. Harbor's default is 0.2, and the board leaves it: Vibe is the only harness that sends a temperature, and the others run at the server default. On the board's Qwen4 FP8 endpoint, calls at 0.2 ran past 600 seconds or 30,000 tokens in 16 of 48 tries, against 2 of 48 at temperature 1.0. On Inkling, Vibe passed none of its DeepSWE attempts, and 300 of 310 timeouts ended inside one model call. Expect the same shape on the local Qwen4 cell. The temperature stays 0.2. Vibe also ends an attempt on the first reply that has no tool call.

Do not set `max_turns` or `max_price`.

Vibe requires `VIBE_API_BASE` or `OPENAI_BASE_URL`. `local.env` sets `OPENAI_BASE_URL`.

## Copilot CLI

Board pin 1.0.109. Harbor agent `copilot-cli`.

Skip the harness when the install or the first trial asks for a GitHub or Copilot account. A login is outside this baseline.

If it runs headless against `OPENAI_BASE_URL` with no account:

```bash
-a copilot-cli \
--effort xhigh \
--ak version=1.0.109
```

## Antigravity CLI

Board pin 1.5.6. Harbor agent `antigravity-cli`.

The wire is Gemini. Skip it on this Chat Completions server. Revisit only if a later Harbor schema grows a base URL that this recipe can serve.

## Kimi Code

Board pin 2.2.0. Harbor agent `kimi-code`.

The schema has version, prompt template, and config. It has no base URL field. Skip it until a trial log shows it honored `OPENAI_BASE_URL` without a Moonshot key. If the install asks for a Moonshot or Kimi account, stop.
