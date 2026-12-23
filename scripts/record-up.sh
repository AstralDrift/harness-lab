#!/bin/bash
# Start scripts/record.py in front of the running metering proxy (scripts/proxy-up.sh), so that every request and reply is kept.
#
#   scripts/record-up.sh [LAB] > recorded.env     LAB: the harness-lab checkout whose jobs/ the proxy writes to (default: this one)
#   scripts/record-up.sh --down
#
# It prints LAB/local.env with the relay's address in place of the proxy's. Run it again after proxy-up.sh started another proxy.
# The proxy itself is not touched. Bodies go to LAB/jobs/bodies/JOB.jsonl, which git ignores.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
PROXY=${HLAB_PROXY_NAME:-hlab-proxy}
NAME=$PROXY-record
PORT=${HLAB_PROXY_PORT:-18090}
if [ "${1:-}" = --down ]; then docker rm -f "$NAME" >/dev/null 2>&1 || true; exit 0; fi
LAB=$(cd "${1:-$HERE/..}" && pwd)
ENV=${HLAB_ENV:-$LAB/local.env}
[ -s "$ENV" ] || { echo "record-up: no $ENV" >&2; exit 2; }
NET=$(docker inspect "$PROXY" --format '{{range $k, $v := .NetworkSettings.Networks}}{{$k}}{{end}}' 2>/dev/null) ||
  { echo "record-up: $PROXY is not running (scripts/proxy-up.sh)" >&2; exit 2; }
if docker ps --format '{{.Names}}' | grep -qx "$NAME" && pgrep -f "bin/harbor run" >/dev/null; then
  echo "record-up: a Harbor job is running, and the relay may be serving it" >&2
  exit 2
fi
mkdir -p "$LAB/jobs/bodies"
docker rm -f "$NAME" >/dev/null 2>&1 || true
docker run -d --rm --name "$NAME" --network "$NET" --user "$(id -u):$(id -g)" \
  -v "$HERE/record.py:/record.py:ro" -v "$LAB/jobs/bodies:/out" \
  python:3.13-alpine python3 -u /record.py --to "http://$PROXY:$PORT" --out /out --port "$PORT" >/dev/null
IP=$(docker inspect "$NAME" --format "{{(index .NetworkSettings.Networks \"$NET\").IPAddress}}")
for _ in 1 2 3 4 5 6 7 8 9 10; do
  curl -fsS -m2 "http://$IP:$PORT/recording" >/dev/null 2>&1 && up=1 && break
  sleep 0.5
done
[ -n "${up:-}" ] || { echo "record-up: the relay does not answer" >&2; exit 2; }
sed -E "s|^HLAB_PROXY=.*|HLAB_PROXY=http://$IP:$PORT|; s|^HLAB_PROXY_IP=.*|HLAB_PROXY_IP=$IP|" "$ENV"
