# Local shortlist

Pi is the local control. Oppi and goose both lie on the cost, token and model-time frontiers against accuracy in the [public data](https://harness-hub-harness-leaderboard.hf.space/api/index) across models and efforts on 2026-12-20 UTC. Their board scores do not predict results on our quantized Glimmer deployment.

| Role | Harness | Frozen build | Harbor agent |
| --- | --- | --- | --- |
| Control | Pi | 1.2.0 | pi |
| Accuracy reference | [Oppi](prompts/harnesses/oppi.md) | Pi 1.2.0 + 69332e8 | oppi_agent:Oppi |
| Efficiency reference | goose | v1.63.0 | goose |
| Target | awl | 0.3.0 b0041d3 | arena.harbor.awl_agent:Awl |

Run these four in order on the same tasks. Compare resolve rate first and report model seconds, requests, generated tokens and elapsed time separately. Use repeated attempts for reliability. Keep mini-swe-agent and Qwen Code as historical results only (both 3/3 in the original light run). Other prompts are diagnostic references.

## Setup gaps from the first pass

- Cline 3.0.74 exited before inference. One optional diagnostic retry uses CLINE_TRUST_WORKSPACE=1 inside the disposable task container. Check the proxy before considering promotion.
- OpenCode 2.2.6 returned npm ETARGET. Keep the pin frozen.
- Hermes v0.22.1 failed Harbor's version probe. OpenClaw 2026.11.1 requires Node 24.16+ while Harbor installs Node 22. Host installations cannot repair those container steps.
- fx 0.0.16 used Vercel authentication and returned 401 without reaching our proxy.
- OpenHands SDK 1.62.0 had 45 cut requests with status 599. The underlying disconnect is unresolved.

Keep these jobs out of the comparison. No automatic upgrades or Harbor patches.
