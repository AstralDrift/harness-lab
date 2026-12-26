#!/bin/bash
# Start the metering proxy that every harness in a cell talks to.
#
#   scripts/proxy-up.sh EFFORT        xhigh for Muse Glimmer
#   scripts/proxy-up.sh xhigh FILE   the same, and FILE (local.env) gets what it prints. A start that fails leaves FILE as it was
#   scripts/proxy-up.sh default       no effort is set: the model's own default, for scripts/board_setup.py
#   scripts/proxy-up.sh --down        stop it
#
# HLAB_PROXY_NAME starts a second proxy beside one that is in use, HLAB_CTX sets the window it tells, and HLAB_LAB is the
# checkout that gets the logs (default: this one).
#
# The proxy is awl's arena/proxy.py (AWL_REPO, default ~/Dev/awl), run in a container on the Local AI
# gateway's Docker network. It adds the gateway key (harnesses only see "local"), sets reasoning_effort
# on every chat request, answers /v1/models with the served model and its window, and logs one JSON line
# per request to jobs/proxy/<job>.jsonl. Task containers reach it through cache/gateway-net.yaml.
# It prints the lines for local.env. The key never leaves the key file.
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
NAME=${HLAB_PROXY_NAME:-hlab-proxy}
LAB=${HLAB_LAB:-$ROOT}
PORT=${HLAB_PROXY_PORT:-18090}
if [ "${1:-}" = --down ]; then docker rm -f "$NAME" >/dev/null 2>&1 || true; exit 0; fi
EFFORT=${1:?usage: scripts/proxy-up.sh EFFORT [FILE] | --down}
if [ -n "${2:-}" ]; then
  trap 'rm -f "$2.new"' EXIT
  "$0" "$EFFORT" >"$2.new" || exit $?
  mv "$2.new" "$2"
  exit 0
fi
AWL=${AWL_REPO:-$HOME/Dev/awl}
KEYF=$HOME/.local/state/omarchy/local-ai/gateway.key
[ -f "$AWL/arena/proxy.py" ] || { echo "proxy-up: no $AWL/arena/proxy.py (set AWL_REPO)" >&2; exit 2; }
[ -s "$KEYF" ] || { echo "proxy-up: no gateway key at $KEYF" >&2; exit 2; }
python3 "$ROOT/scripts/ready.py" --quiet docker || exit 2

GW=$(docker ps --format '{{.Names}}' | grep -- '-gateway$' | head -1 || true)
[ -n "$GW" ] || { echo "proxy-up: no Local AI gateway container is running" >&2; exit 2; }
NET=$(docker inspect "$GW" --format '{{range $k, $v := .NetworkSettings.Networks}}{{$k}}{{end}}')
GWPORT=$(docker port "$GW" | sed -n 's/^\([0-9]*\)\/tcp.*/\1/p' | head -1)
MODEL=$(curl -fsS -m5 -H "Authorization: Bearer $(cat "$KEYF")" "http://127.0.0.1:$GWPORT/v1/models" |
  python3 -c 'import sys,json; print(json.load(sys.stdin)["data"][0]["id"])') ||
  { echo "proxy-up: the gateway $GW gives no model list on 127.0.0.1:$GWPORT. Is the model still loading?" >&2; exit 2; }
[[ $MODEL == muse-glimmer-1.5 && $EFFORT =~ ^(xhigh|default)$ ]] || { echo "Expected muse-glimmer-1.5 at xhigh or default" >&2; exit 2; }
# The gateway's max_model_len is the model's trained window (Glimmer: 1048576), not what the engine loaded.
CTX=$(docker logs "${GW%-gateway}-engine" 2>&1 | sed -n 's/.*n_ctx_slot = \([0-9]*\).*/\1/p' | tail -1)
CTX=${HLAB_CTX:-$CTX}
[ -n "$CTX" ] || { echo "proxy-up: no n_ctx_slot in the engine log; set HLAB_CTX" >&2; exit 2; }

mkdir -p "$LAB/jobs/proxy" "$LAB/cache"
ARGS=(-u /proxy.py --upstream "http://$GW:$GWPORT" --out /out --port "$PORT" --host 0.0.0.0
  --key-file /key --model "$MODEL" --ctx "$CTX")
[ "$EFFORT" = default ] || ARGS+=(--reasoning "$EFFORT")
have=$(docker inspect "$NAME" --format '{{join .Args " "}}' 2>/dev/null || true)
if [ -n "$have" ] && [ "$have" != "${ARGS[*]}" ]; then
  if pgrep -f "bin/harbor run" >/dev/null; then
    echo "proxy-up: a Harbor job is running on a proxy with other settings ($have)" >&2
    exit 2
  fi
  docker rm -f "$NAME" >/dev/null
fi
if ! docker ps --format '{{.Names}}' | grep -qx "$NAME"; then
  docker run -d --rm --name "$NAME" --network "$NET" --user "$(id -u):$(id -g)" \
    -v "$AWL/arena/proxy.py:/proxy.py:ro" -v "$KEYF:/key:ro" -v "$LAB/jobs/proxy:/out" \
    python:3.13-alpine python3 "${ARGS[@]}" >/dev/null
  sleep 2
fi
PIP=$(docker inspect "$NAME" --format "{{(index .NetworkSettings.Networks \"$NET\").IPAddress}}")
net=$(sed "s/@NET@/$NET/" "$ROOT/compose/gateway-net.yaml.in")
[ "$net" = "$(cat "$LAB/cache/gateway-net.yaml" 2>/dev/null || true)" ] || echo "$net" >"$LAB/cache/gateway-net.yaml"
cat <<EOF
# proxy $NAME on $NET at $PIP:$PORT, model $MODEL, window $CTX, effort $EFFORT
HLAB_PROXY=http://$PIP:$PORT
HLAB_PROXY_IP=$PIP
HLAB_MODEL=$MODEL
HLAB_CTX=$CTX
HLAB_EFFORT=$EFFORT
OPENAI_API_KEY=local
EOF
