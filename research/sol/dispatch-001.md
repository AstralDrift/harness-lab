# Dispatch experiment 001

2026-12-26. Linux x86_64, Python socketpair, six segments, 4506 bytes, randomized order seed 42, five runs per arm, 10000 dispatches per run. Median of run percentiles (ns):
baseline p50 16134 p95 52059 p99 248345
sendmsg p50 2464 p95 21532 p99 95183
Raw run percentiles (vector,p50,p95,p99):
1,2443,37767,543530
1,2443,21532,48052
0,17827,41362,142786
0,16134,37207,89015
1,2524,15773,31157
0,12809,57157,326243
1,2464,25999,99320
0,15914,74021,289577
0,16395,52059,248345
1,2523,17637,95183

Python/Unix socket surrogate only; not AWL, TCP, TLS or end-to-end. Python call overhead and receiver scheduling confound results. No CPU pinning. Native Zig unavailable; container DNS cannot resolve GitHub. Do not extrapolate speedup. Next: native TCP loopback with partial writes, EAGAIN and byte equivalence.
