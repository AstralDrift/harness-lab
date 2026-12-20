# Smoke

Run the three tasks in `tasks/smoke.txt` once per harness. Follow the [README](../README.md) for the command and [operator guide](00-operator.md) for deployment checks. Check the oracle reward for fix-git first. Use a fresh suffix and inspect each resolved configuration before launching. Run Pi, Oppi, goose and awl sequentially.

Verify every trial has a result, an expected agent version and a successful metered response. Check the [Oppi extension](harnesses/oppi.md) separately. Score the matched jobs with [06-score.md](06-score.md). Report setup gaps separately from failures. Never use smoke to choose an awl change.
