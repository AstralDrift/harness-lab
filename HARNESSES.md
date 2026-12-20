# Local shortlist

Selection on 2026-12-19 uses the [board data](https://harness-hub-harness-leaderboard.hf.space/api/index) at 00:09 UTC Dec 20, full stage, all models and efforts, sorted by macro resolve rate. These percentages describe the public board. Glimmer results are separate.

| Role | Harbor agent | Pin | Board macro | Local light |
| --- | --- | --- | --- | --- |
| Smoke control | pi | 1.2.0 | 50.37% | 3/3 |
| Reference | mini-swe-agent | 2.4.6 | 52.47% | 3/3 |
| Reference | goose | v1.63.0 | 51.59% | 3/3 |
| Target | arena.harbor.awl_agent:Awl | 0.3.0 b0041d3 | — | pending |

The first wave runs in table order. The references are the two highest board performers with successful metered local jobs. Pi keeps continuity with smoke. Oppi and Bionic rank highly but have no validated route here. Qwen Code passed 3/3 and falls below the shortlist at 44.95%. Keep old prompts for diagnostics only. No second wave.

## Setup gaps from the first pass

- Cline 3.0.74 exited before inference. One optional diagnostic retry uses CLINE_TRUST_WORKSPACE=1 inside the disposable task container. Check the proxy before considering promotion.
- OpenCode 2.2.6 returned npm ETARGET. Keep the pin frozen.
- Hermes v0.22.1 failed Harbor's version probe. OpenClaw 2026.11.1 requires Node 24.16+ while Harbor installs Node 22. Host installations cannot repair those container steps.
- fx 0.0.16 used Vercel authentication and returned 401 without reaching our proxy.
- OpenHands SDK 1.62.0 had 45 cut requests with status 599. The underlying disconnect is unresolved.

Keep these jobs out of the comparison. No automatic upgrades or Harbor patches.
