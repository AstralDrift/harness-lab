# goose

Board pin 1.63.0. Harbor agent `goose`. Not on the host PATH on 2026-12-19.

Harbor downloads `https://github.com/block/goose/releases/download/<version>/download_cli.sh` and does not add a `v` prefix. Before the first goose trial, open the GitHub release and use the tag that exists. If the tag is `v1.63.0`, pass `--ak version=v1.63.0`. Record the tag.

Follow `prompts/run.md`. Add:

```bash
-a goose \
--effort max \
--ak version=TAG \
--ak context_limit=524288
```

Goose's effort values are `off`, `low`, `medium`, `high`, and `max`. `xhigh` is not in the schema and Harbor will reject it. `max` is the strongest value the schema allows. The scorecard says "goose effort max; the cell's other harnesses used xhigh".

Replace 524288 if the engine log shows another `n_ctx_slot`.

Do not set `max_tokens`. Do not set `temperature`. The recipe temperature stays 1.0 unless goose sends its own.
