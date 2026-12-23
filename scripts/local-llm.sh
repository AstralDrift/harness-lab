#!/bin/bash
# scripts/local-llm.sh NAME [UNIT ...]: one experiment of scripts/versus.py --setup local-llm, from the proxy to the report.
#
# It waits for the systemd user units and for the model slot, starts a proxy of its own (hlab-proxy-public) and the relay, runs
# or goes on with the experiment, then writes the record check, the pages, the scores and the report to LAB/jobs/pages/NAME/.
# Safe to repeat. `touch LAB/jobs/stop-NAME` ends it after the current task's trials, without loss; remove the file to go on.
# LAB: the harness-lab checkout with jobs/ and cache/ (default: this one). WEIGHTS: part of the served model file's name.
set -u
cd "$(dirname "$0")/.." || exit 2
name=${1:?usage: scripts/local-llm.sh NAME [UNIT ...]}; shift
export LAB=${LAB:-$PWD} HLAB_PROXY_NAME=${HLAB_PROXY_NAME:-hlab-proxy-public} PYTHONDONTWRITEBYTECODE=1
AB=${AB:-scripts/ab.py} WEIGHTS=${WEIGHTS-UD-Q4_K_XL} exp=$LAB/scorecard/filled/$name.json pages=$LAB/jobs/pages/$name
for u in "$@"; do while systemctl --user is-active -q "$u"; do sleep 5; done; done
until flock -n "$LAB/jobs/wide10.lock" true; do sleep 10; done
mkdir -p "$pages" cache
if [ -n "$WEIGHTS" ]; then
  engine=$(docker ps --format '{{.Names}}' | grep -- '-engine$' | head -1)
  docker inspect "$engine" --format '{{join .Args " "}} {{range .Mounts}}{{.Source}} {{end}}' >"$pages/server.txt" || exit 2
  for want in "$WEIGHTS" "--temp 1.0" "--top-p 0.95" "--top-k 64"; do
    grep -qF -- "$want" "$pages/server.txt" || { echo "local-llm: the engine's arguments lack \"$want\" ($pages/server.txt)" >&2; exit 2; }
  done
fi
if [ -z "${HLAB_ENV:-}" ]; then
  HLAB_CTX=262144 HLAB_LAB=$LAB scripts/proxy-up.sh default >cache/public.env || { cat cache/public.env >&2; exit 2; }
  HLAB_ENV=$PWD/cache/public.env
fi
HLAB_ENV=$HLAB_ENV scripts/record-up.sh "$LAB" >"cache/recorded-$name.env" || exit 2
set -a
# shellcheck disable=SC1090
. "cache/recorded-$name.env"
set +a
python3 -u "$AB" run "$exp" --lab "$LAB"; code=$?
python3 scripts/records.py check "$exp" --lab "$LAB"
python3 scripts/records.py pages "$exp" --lab "$LAB"
python3 scripts/index.py "$exp" --lab "$LAB" | tee "$pages/scores.md"
python3 scripts/ab.py report "$exp" --lab "$LAB" >"$pages/report.md"
echo "ended with code $code; everything is in $pages"
exit $code
