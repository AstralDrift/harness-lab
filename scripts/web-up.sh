#!/bin/bash
# Start the web filter (scripts/web_filter.py) beside the running metering proxy, for a full run of Terminal-Bench 2.1.
#
#   scripts/web-up.sh LIST [LAB] >> recorded.env     LIST: what `web_filter.py list` wrote. LAB: the checkout whose jobs/web/ gets the refused addresses
#   scripts/web-up.sh --down
#
# It prints the lines that switch the filter on for a run. The list is given to this container alone. It has a second network, Docker's
# default one, so that it reaches the web even when the model server's network does not.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
PROXY=${HLAB_PROXY_NAME:-hlab-proxy}
NAME=$PROXY-web
PORT=${HLAB_WEB_PORT:-18091}
IMAGE=${HLAB_WEB_IMAGE:-python:3.13-slim}
if [ "${1:-}" = --down ]; then docker rm -f "$NAME" >/dev/null 2>&1 || true; exit 0; fi
LIST=$(realpath "${1:?usage: scripts/web-up.sh LIST [LAB] | --down}")
LAB=$(cd "${2:-$HERE/..}" && pwd)
NET=$(docker inspect "$PROXY" --format '{{range $k, $v := .NetworkSettings.Networks}}{{$k}}{{end}}' 2>/dev/null) ||
  { echo "web-up: $PROXY is not running (scripts/proxy-up.sh)" >&2; exit 2; }
if docker ps --format '{{.Names}}' | grep -qx "$NAME" && pgrep -f "bin/harbor run" >/dev/null; then
  echo "web-up: a Harbor job is running, and the filter may be serving it" >&2
  exit 2
fi
mkdir -p "$LAB/jobs/web" "$LAB/cache"
docker rm -f "$NAME" >/dev/null 2>&1 || true
docker run -d --rm --name "$NAME" --network "$NET" --user "$(id -u):$(id -g)" --tmpfs /tmp \
  -v "$HERE/web_filter.py:/web_filter.py:ro" -v "$LIST:/list.json:ro" -v "$LAB/jobs/web:/out" \
  "$IMAGE" python3 -u /web_filter.py serve --list /list.json --out /out --port "$PORT" >/dev/null
docker network connect bridge "$NAME"
IP=$(docker inspect "$NAME" --format "{{(index .NetworkSettings.Networks \"$NET\").IPAddress}}")
for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
  curl --noproxy '*' -fsS -m2 "http://$IP:$PORT/state" >/dev/null 2>&1 && up=1 && break
  sleep 0.5
done
[ -n "${up:-}" ] || { echo "web-up: the filter does not answer" >&2; exit 2; }
# For the task's containers: the public authorities, which an image may lack, and the filter's own.
{ docker exec "$NAME" cat /etc/ssl/certs/ca-certificates.crt && curl --noproxy '*' -fsS -m9 "http://$IP:$PORT/ca.pem"; } >"$LAB/cache/web-bundle.pem" ||
  { echo "web-up: no certificates" >&2; exit 2; }
cat <<EOF
HLAB_WEB=http://$IP:$PORT
HLAB_WEB_NET=$NET
HLAB_WEB_OUT=$LAB/jobs/web
HLAB_WEB_BUNDLE=$LAB/cache/web-bundle.pem
EOF
