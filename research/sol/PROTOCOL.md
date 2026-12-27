# Independent harness research

## Measurement contract
Track model-service wall time (including queue and transport unless server instrumentation separates them), tool execution, and harness-exclusive time independently. Use monotonic nanoseconds and interval unions; do not sum overlapping spans. Report unknown intervals rather than assigning them to inference. Report cold and warm startup separately, p50/p95/p99, raw samples, binary hashes, host and configuration. For model time M, the 99.99% target permits M/9999 of other time. Report both inclusive non-model time and harness-exclusive overhead; neither substitutes for the other.

## Doubt integrity
Cross product: command succeeds/fails/times out; evidence fresh/stale; assertion true/false; output empty/nonempty; context reset/no reset. Add evidence buffer saturation and unrelated command substring matches. Distinguish correct artifact, truthful final claim, and user-visible unresolved doubt. A successful command is necessary but not sufficient for verification; no-tests-collected and swallowed exit codes are negative controls.

## Competitive comparison
Pin AWL, Pi, OpenCode, Goose, Oppi, Codex and Claude Code versions. Separate common-model comparisons from product-native comparisons. Record unsupported capabilities as unsupported, not zero. Do not equate documentation claims with observed behavior. Use isolated homes and disposable worktrees; no live provider calls without separate authorization.

## Experiment gates
1. Offline scripted endpoints and negative controls.
2. Randomized paired A/A and A/B trials with raw records.
3. Held-out live-model confirmation only after authorization.
4. Report all attempts, retries, failures, exclusions and uncertainty. Do not claim a measured speedup from source inspection.

## Initial source observations
AWL src/agent.zig ranNow forwards failed bash calls; src/doubts.zig settles accepts ranSince matches and returns yes on ran.full(). These are source observations, not independently reproduced failures. Existing AWL #419 covers failed verification; extend the test matrix to saturation and stale evidence rather than duplicate the issue.

No empirical results yet.
