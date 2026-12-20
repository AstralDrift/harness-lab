# Cline

Board pin 3.0.74. Harbor agent `cline-cli`. Not on the host PATH on 2026-12-19.

Follow `prompts/run.md`. Add:

```bash
-a cline-cli \
--effort xhigh \
--ae CLINE_TRUST_WORKSPACE=1 \
--ak cline_version=3.0.74
```

The npm pin is `cline_version`. Harbor installs `cline@3.0.74`. The generic `version` field is not the npm pin.

`thinking` accepts `xhigh`. `--effort xhigh` aliases to that field.

Do not set `timeout` or `agent_timeout_sec`. The task's own limit is the limit.
