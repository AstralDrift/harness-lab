# Harnesses

Versions are the Harness Leaderboard v0.1.19 pins. Before a light run or a full cell, open the Space changelog. If a pin moved, edit this file and record the date. Do not fill in a rank. This file does not claim who is first on the board.

Harbor agent names are the names `harbor run -a` accepts on this machine's Harbor 0.24.0. Host binaries are not the binaries under test. Harbor installs the pin inside the task container.

The host versions below were `command -v` and `--version` on 2026-12-19. They explain why a pin is required. They are not the bench.

## First wave

These speak OpenAI Chat Completions through Harbor when `OPENAI_BASE_URL` and `OPENAI_API_KEY` are set, and the model is `openai/muse-glimmer-1.5`. `prompts/run.md` points both at the cell's proxy.

| Order | Board name | Board pin | Harbor `-a` | Version flag | Host on 2026-12-19 | Prompt |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Pi | 1.2.0 | `pi` | `--ak version=1.2.0` | pi 1.9.1 | `prompts/harnesses/pi.md` |
| 2 | OpenCode | 2.2.6 | `opencode` | `--ak version=2.2.6` | opencode 2.5.1 | `prompts/harnesses/opencode.md` |
| 3 | Hermes Agent | v0.22.1 | `hermes` | `--ak version=v0.22.1` | v0.22.6+488 | `prompts/harnesses/hermes.md` |
| 4 | mini-swe-agent | 2.4.6 | `mini-swe-agent` | `--ak version=2.4.6` | 2.4.6 | `prompts/harnesses/mini-swe-agent.md` |
| 5 | Qwen Code | 0.25.2 | `qwen-coder` | `--ak version=0.25.2` | not on PATH | `prompts/harnesses/qwen-code.md` |
| 6 | OpenHands SDK | 1.62.0 | `openhands-sdk` | `--ak version=1.62.0` | not on PATH | `prompts/harnesses/openhands-sdk.md` |
| 7 | Cline | 3.0.74 | `cline-cli` | `--ak cline_version=3.0.74` | not on PATH | `prompts/harnesses/cline.md` |
| 8 | fx | 0.0.16 | `fx` | `--ak version=0.0.16` | not on PATH | `prompts/harnesses/fx.md` |
| 9 | goose | 1.63.0 | `goose` | see the prompt | not on PATH | `prompts/harnesses/goose.md` |
| 10 | OpenClaw | 2026.11.1 | `openclaw` | `--ak version=2026.11.1` | not on PATH | `prompts/harnesses/openclaw.md` |

Smoke starts at Pi. Light runs the first wave in this order, one harness at a time, on the same task list.

Hermes install passes the version to `git --branch`. `v0.22.1` is the string to try. If the install script rejects it, stop and use the tag the error names. Record the tag that actually installed.

fx's installer turns `0.0.16` into `v0.0.16` by itself.

goose downloads `https://github.com/block/goose/releases/download/<version>/download_cli.sh`. Confirm the release tag before the first goose trial. Harbor does not add a `v` prefix.

Cline's npm pin is `cline_version`, not `version`.

## Harness under test: awl

awl is the reason this baseline exists. It runs on the same task list, through the same proxy, at the same effort as the first wave, so its row sits in the first-wave table. Its row names the awl commit it ran.

| Harness | Pin | Harbor `-a` | Prompt |
| --- | --- | --- | --- |
| awl | a commit of AstralDrift/awl, built `ReleaseSmall` from a clean worktree | `arena.harbor.awl_agent:Awl` (`PYTHONPATH` = the awl checkout) | `prompts/harnesses/awl.md` |

awl is not on the board. Its adapter lives in the awl repository, not here.

## Second wave

Harbor has an agent. The wire or the account does not match this serve yet. A second-wave trial is labeled second wave on the scorecard. It does not enter the first-wave mean.

| Board name | Board pin | Harbor `-a` | Why it waits | Prompt |
| --- | --- | --- | --- | --- |
| Grok Build | 1.0.77 | `grok-build` | Harbor's `openai/` mapping uses the Responses API and `https://api.openai.com/v1`. The override is in the prompt. Host grok is 1.0.106. | `prompts/harnesses/grok-build.md` |
| Codex | 0.162.1 | `codex` | Responses API. Run it after a `/v1/responses` probe succeeds against this server. Host codex is 0.177.3. | `prompts/harnesses/second-wave.md` |
| Claude Code | 2.1.300 | `claude-code` | Anthropic Messages. This server speaks Chat Completions. Host claude is 2.1.346. | `prompts/harnesses/second-wave.md` |
| Mistral Vibe | 3.1.2 | `vibe` | Generic backend can take `OPENAI_BASE_URL`. Shipped Harbor temperature is 0.2. Leave it. | `prompts/harnesses/second-wave.md` |
| Copilot CLI | 1.0.109 | `copilot-cli` | Expect a vendor login. Skip when the install asks for an account. | `prompts/harnesses/second-wave.md` |
| Antigravity CLI | 1.5.6 | `antigravity-cli` | Gemini wire. | `prompts/harnesses/second-wave.md` |
| Kimi Code | 2.2.0 | `kimi-code` | Schema has no base URL field. | `prompts/harnesses/second-wave.md` |

## Not a Harbor agent here

`harbor run -a` on 0.24.0 has no name for these. Do not write an adapter in this project. Re-check `harbor agent schema <name>` later.

Crush 1.0.0 is installed on the host (`crush version v1.0.0`) and is absent from Harbor's agent list. An older local bench dropped Crush because it writes a `.crush/` database into the work directory.

Also absent: oh-my-pi, DeepSeek Harness, ZCode, Reasonix, Oppi, Bionic, MiniMax Code.

## Effort flag

The Glimmer cell passes `--effort xhigh`. The Qwen4 cell passes `--effort high`, matching the board row in `MODELS.md`.

Goose's allowed values are `off`, `low`, `medium`, `high`, and `max`. There is no `xhigh`. On the Glimmer cell the goose prompt uses `max`. On the Qwen4 cell, use `high` when the schema accepts it. The scorecard says which value ran.

Pi also needs `--ak model_api=openai-completions`. Harbor writes that into Pi's `models.json`. For `xhigh` and `max`, Harbor adds a `thinkingLevelMap` so Pi does not rename the level.

## Leave shipped behavior alone

- mini-swe-agent: Harbor's `cost_limit` default is `0`, and mini-swe-agent treats 0 as no dollar cap. Do not set a positive cost limit. Do not set `max_tokens`.
- fx: Harbor's `permission_mode` default is `yolo`. Leave it.
- Grok Build: Harbor's `disable_web_search` default is true. Leave it.
- Hermes web search stays as Hermes ships it. The board's note is that Hermes is the only harness whose web search works without a key, and it stays on.
- OpenCode web search is turned off. The board's `harnesses.json` says the first search asks which service to use, and `opencode run` cannot answer.
- Vibe temperature stays 0.2.
- Do not pass `max_turns`, `max_iterations`, or a timeout that cuts the agent shorter than the task's own limit.

## How each harness reaches the model

Taken from the board's `hlb/data/harnesses.json` on main, read 2026-12-19. The line under each name on the board is this wire. Their Harbor subclasses (`hlb.harbor_ext.agents:HF*`) point that wire at a metering proxy, which also forces the effort on every call. This project uses stock Harbor 0.24.0 agents and `OPENAI_BASE_URL`, pointed at one metering proxy that sets the effort and counts tokens (`prompts/02-reachability.md`). There is no translator. A harness whose wire is not Chat Completions stays in the second wave.

| Harness | Pin | Wire on the board | Lens |
| --- | --- | --- | --- |
| Pi | 1.2.0 | Chat Completions, custom provider | [Pi](https://harness-hub-harness-lens.hf.space/#/h/pi) |
| OpenCode | 2.2.6 | Chat Completions, its Hugging Face provider | [OpenCode](https://harness-hub-harness-lens.hf.space/#/h/opencode) |
| Hermes | v0.22.1 | Chat Completions, custom provider | [Hermes](https://harness-hub-harness-lens.hf.space/#/h/hermes-agent) |
| mini-swe-agent | 2.4.6 | Chat Completions, LiteLLM OpenAI client | [mini-swe-agent](https://harness-hub-harness-lens.hf.space/#/h/mini-swe-agent) |
| Qwen Code | 0.25.2 | Chat Completions, OpenAI-compatible settings | [Qwen Code](https://harness-hub-harness-lens.hf.space/#/h/qwen-code) |
| OpenHands SDK | 1.62.0 | Chat Completions, LiteLLM | no Lens entry |
| Cline | 3.0.74 | Chat Completions, its own provider in models.json | no Lens entry |
| fx | 0.0.16 | Chat Completions, custom connection | no Lens entry |
| goose | 1.63.0 | Chat Completions, Hugging Face provider kind | no Lens entry |
| OpenClaw | 2026.11.1 | Chat Completions, custom provider | [OpenClaw](https://harness-hub-harness-lens.hf.space/#/h/openclaw) |
| Grok Build | 1.0.77 | Chat Completions, custom model entry | [Grok Build](https://harness-hub-harness-lens.hf.space/#/h/grok-build) |
| Codex | 0.162.1 | Responses only; their responses.js translates | [Codex](https://harness-hub-harness-lens.hf.space/#/h/codex) |
| Claude Code | 2.1.300 | Anthropic Messages; their proxy translates | [Claude Code](https://harness-hub-harness-lens.hf.space/#/h/claude-code) |
| Mistral Vibe | 3.1.2 | Chat Completions, generic provider | no Lens entry |
| oh-my-pi | 18.18.3 | Chat Completions, custom provider | [oh-my-pi](https://harness-hub-harness-lens.hf.space/#/h/oh-my-pi) |
| DeepSeek Harness | 0.2.2-rc.1 | Chat Completions, custom profile | [DeepSeek Harness](https://harness-hub-harness-lens.hf.space/#/h/deepseek-harness) |
| Crush | 1.0.0 | Chat Completions, custom provider | no Lens entry |

Lens describes the system prompt, tools, edit format, and compaction. We do not copy those. The harness runs as shipped.

OpenCode on the board is `huggingface/<model>`. Stock Harbor only copies `OPENAI_BASE_URL` onto the `openai`, `anthropic`, and `google` providers, so this project keeps `openai/<model>` and records the difference.

mini-swe-agent on the board sets effort in `model_kwargs` and refuses Harbor's effort flag, because that flag selects the Responses API. `prompts/harnesses/mini-swe-agent.md` does the same.

Pi on the board also sets `compat.supportsDeveloperRole=false`, plus `contextWindow` and `maxTokens` on the model entry. Stock Harbor's Pi writer sets the api, reasoning, and a `thinkingLevelMap`. It does not set the developer-role flag or the window. After smoke, read the trial's `models.json` and write down what is missing. Do not patch Harbor from this project.

Pins in this table match `harnesses.json`. oh-my-pi, DeepSeek Harness, and Crush speak Chat Completions, and stock Harbor 0.24.0 has no agent name for them. They stay off the first wave until `harbor agent schema` lists one.
