# Overhead measurement (#11)

Use one monotonic clock per process; cross-process timestamps require calibration or duration-only reporting. Record run start/end, request serialization, socket connect/write/read, response parsing, tool dispatch/execution, snapshots, retry wait and finalization. Server queue and inference require server-side evidence; client request duration is not inference duration.

For run duration T, measure the union of verified model intervals M. Inclusive non-model fraction is (T-M)/T only when model coverage is complete. Otherwise report unknown and bounds. Harness-exclusive work excludes external tools and waits; report separately. Concurrent spans are not additive. Missing spans are unknown, not zero. Zero-duration runs have no fraction.

Target: M/T >= 0.9999. For 10 seconds of total duration the non-model budget is 1 ms. For 10 seconds of model duration it is approximately 1.0001 ms.

## Acceptance checks
- Overlap, nesting, adjacent spans, zero length, invalid bounds and missing evidence.
- Synthetic 10-second timeline with exactly 1 ms non-model time; threshold equality passes.
- Client request with delayed fixture response: report fixture delay separately, never infer real inference.
- Compare instrumentation on/off in randomized paired runs, record observer cost.
- Preserve raw nanoseconds, binary hash, host, clock source and configuration.
- Report cold/warm p50/p95/p99 and all failed attempts.

Run the prototype with Zig 0.16.0: zig test research/sol/intervals.zig. Native validation pending: compiler and repository checkout unavailable in current execution environment.
