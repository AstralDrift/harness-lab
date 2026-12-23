# Reachability

Harbor runs the agent inside a task container. The Local AI gateway is published on `127.0.0.1` only, and `127.0.0.1` inside the task container is the container. UFW is on with an input policy of DROP, so a container cannot reach a forwarder on the host's `docker0` address either. Do not change UFW. Do not bind anything to `0.0.0.0` on the host.

The route that works is the gateway's own Docker network. `scripts/proxy-up.sh` starts awl's metering proxy (`arena/proxy.py` in `AWL_REPO`, default `~/Dev/awl`) in a container on that network. Harbor attaches each task container to the same network with `cache/gateway-net.yaml`. This is the route awl's `arena/tb.sh` has used since 2026-10.

The proxy does four things:

- It adds the gateway key. Harnesses send the dummy key `local`. The key stays in `~/.local/state/omarchy/local-ai/gateway.key` and is mounted read-only into the proxy.
- It sets `reasoning_effort` on every chat request to the cell's effort. The board's meter does the same.
- It answers `/v1/models` with the served model and the window the engine loaded. The gateway's own `max_model_len` is the model's trained window (1,048,576 for Glimmer), not the loaded slot (524,288 on 2026-12-19). The script reads `n_ctx_slot` from the engine log.
- It writes one JSON line per request to `jobs/proxy/<job>.jsonl`: prompt, completion and cached tokens, model time, and tool calls. That file is the token count on the scorecard.

## Start it

```bash
scripts/proxy-up.sh xhigh > local.env     # Glimmer cell
cat local.env                             # no secret in it: OPENAI_API_KEY is the dummy "local"
```

Copy the first line (model, window, effort) onto the scorecard. Leave the proxy running for the whole cell. If the model, the window or the effort changes, run the script again. It refuses while a Harbor job uses a proxy with other settings.

## Prove it from a container

```bash
set -a; source ./local.env; set +a
NET=$(sed -n 's/^    name: //p' cache/gateway-net.yaml)
docker run --rm --network "$NET" python:3.13-alpine wget -qO- -T5 "$HLAB_PROXY/run/reach/v1/models"
```

The body must name the served model with `max_model_len` equal to the engine's `n_ctx_slot`. On 2026-12-19 it was `muse-glimmer-1.5` and 524288. The same request from a container on another network times out, which is the control.

This check sends no completion. It does not touch the GPU.

## Per job

Every job gets its own base URL, so its tokens land in their own log:

```bash
export OPENAI_BASE_URL=$HLAB_PROXY/run/$JOB/v1 OPENAI_API_BASE=$HLAB_PROXY/run/$JOB/v1
```

Pass `--extra-docker-compose "$PWD/cache/gateway-net.yaml"` on every `harbor run`.

Do not use this overlay on a task whose `network_mode` is `no-network`, such as DeepSWE. It would leave the agent online. `compose/offline-net.yaml.in` is the one for those, and `scripts/light.sh` uses it for the stage `deepswe-sample`.

## Stop

```bash
scripts/proxy-up.sh --down
```

## Stop conditions

- The model list is empty or names a different model.
- `max_model_len` differs from the engine log's `n_ctx_slot`.
- A harness log shows HTTP 401. The proxy is not adding the key: check the key file.
