# Local shortlist

Use awl alone for development. For a milestone, compare against Oppi on identical tasks and add goose when measuring efficiency. Pi is the plain control for Oppi, which extends Pi. Keep Pi for smoke checks or an extension comparison. This is a local shortlist, not a claim that these are the top three.

The [public data](https://harness-hub-harness-leaderboard.hf.space/api/index) snapshot generated 2026-12-20 at 22:40 UTC has no Glimmer model. Across all models and efforts in the full stage, goose has overall rank 1, Oppi shares rank 2, and Pi shares rank 9. Their Terminal-Bench-only rates are 60.69%, 63.26% and 58.70% respectively. Overall rank and terminal solve rate answer different questions. At home on W1, both Oppi and goose passed 10/10 and Oppi used fewer calls and less model time. One attempt per task cannot establish a winner.

| Role | Harness | Frozen build | Harbor agent |
| --- | --- | --- | --- |
| Control | Pi | 1.2.0 | pi |
| Accuracy reference | [Oppi](prompts/harnesses/oppi.md) | Pi 1.2.0 + 69332e8 | oppi_agent:Oppi |
| Efficiency reference | goose | v1.63.0 | goose |
| Target | awl | W1 b0041d3, RC fbc08cb | arena.harbor.awl_agent:Awl |

Reserve four-way runs for release comparisons that need all four. Compare resolve rate first and report model seconds, requests, generated tokens and elapsed time separately. Use repeated attempts for reliability. Keep mini-swe-agent and Qwen Code as historical results only (both 3/3 in the original light run). Other prompts are diagnostic references.

## Setup gaps from the first pass

- Cline 3.0.74 exited before inference. One optional diagnostic retry uses CLINE_TRUST_WORKSPACE=1 inside the disposable task container. Check the proxy before considering promotion.
- OpenCode 2.2.6 returned npm ETARGET because Harbor 0.24.0 installs `opencode-ai`, which serves 1.x. OpenCode 2 is `@opencode/cli`, and 2.2.6 is there. See [its file](prompts/harnesses/opencode.md) for the adapter it needs.
- Hermes v0.22.1 failed Harbor's version probe. OpenClaw 2026.11.1 requires Node 24.16+ while Harbor installs Node 22. Host installations cannot repair those container steps.
- fx 0.0.16 used Vercel authentication and returned 401 without reaching our proxy.
- OpenHands SDK 1.62.0 had 45 requests end in status 599 within 26 ms, with no reply from the gateway. Qwen Code had used the same proxy without errors a minute earlier. The cause is unresolved. See [its file](prompts/harnesses/openhands-sdk.md).

Keep these jobs out of the comparison. No automatic upgrades or Harbor patches.

For matched-model, shipped-default and product comparisons, use the [independent comparison protocol](PROTOCOL.md#independent-harness-comparisons).
