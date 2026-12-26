# AWL loopback performance probe

Run a trusted Linux AWL binary against a scripted HTTP server on an ephemeral loopback port. No model, GPU, dataset, or live endpoint is involved. This is a microbenchmark, separate from the experiment ledger.

```bash
mkdir -p cache
python3 scripts/performance.py --awl /path/to/awl --reads 0 --repeat 10 > cache/start.jsonl
python3 scripts/performance.py --awl /path/to/awl --reads 20 --repeat 10 > cache/reads.jsonl
```

Each attempt starts a fresh process with its own temporary home and work directory, an allowlisted environment, a dummy key, and AWL_SANDBOX=on. The server requests zero to twenty sequential reads of one small file and then returns a fixed answer. The probe checks the tool call ID and file marker on every return, the request count, final stdout and exit status. It never requests shell execution. This is process hygiene, not isolation against an untrusted executable.

Each JSON line includes the binary SHA-256, platform, settings and attempt number. Failed attempts remain visible as invalid or timeout and make the command exit nonzero. The default process timeout is 30 seconds. Successful rows partition monotonic wall time in nanoseconds.

| Field | Boundary |
| --- | --- |
| first_request_ns | Before process creation through receipt of the first complete HTTP body |
| endpoint_ns | Each complete request body through validation and return from the server's response write |
| read_turn_ns | Each scripted read response write through receipt of the next complete request body |
| finish_ns | Final response write through process exit and stdout collection |
| total_ns | Sum of these intervals, excluding fixture creation and teardown |

Read turns include transport, scheduling, stream handling, tool execution and preparation of a growing request. They do not isolate disk time. The first request includes process startup and connection establishment. Process restarts do not clear OS caches. Neither the residual nor any ratio here measures inference share.

Compare binaries on an idle machine, alternating order across batches. Report invalid and timeout counts, median and tail latency by turn index across processes, keeping the first process separate. Use enough independent samples for tail estimates. Record the lab revision and machine conditions alongside the output. Confirm any gain separately with real tasks and a fixed model.
