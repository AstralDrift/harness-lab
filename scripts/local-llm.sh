#!/bin/bash
# awl and Pi 1.10.0 under the public local model board's setup, from the experiment file to the report:
#
#   scripts/local-llm.sh shakedown NAME BINARY COMMIT                       awl alone on the 20 tasks it was developed with. No score
#   scripts/local-llm.sh causes NAME LIST AWL_RUN                           Pi on the tasks named in the file LIST, for finding causes and not
#                                                                           a score, and a page per task beside awl's finished run AWL_RUN
#   scripts/local-llm.sh full NAME BINARY COMMIT [--harness awl pi]         all 88 tasks, awl alone or paired with Pi
#   scripts/local-llm.sh full NAME --harness pi                             all 88 tasks, Pi alone
#   scripts/local-llm.sh sample NAME BINARY COMMIT                          awl alone on 8 tasks of DeepSWE, to check the setup. No score
#   scripts/local-llm.sh deepswe NAME BINARY COMMIT [--harness awl pi]      all 113 tasks of DeepSWE, awl alone or paired with Pi
#   scripts/local-llm.sh check NAME BINARY COMMIT                           awl alone on the 14 tasks that scripts/release_check.py drew for COMMIT.
#                                                                           A release check, no score
#
# sample, deepswe and check need scripts/board_setup.py prepare first, and the tasks' images (scripts/board_setup.py images).
#
# Further options go to scripts/versus.py (--awl-repo DIR, --first-job N, --rounds N). WRITE_ONLY=1 writes the experiment with its
# rules and stops there, to be read first.
# full runs with the public board's web filter (scripts/web_filter.py): the list is built first, and the filter is checked before the first trial.
# It waits for the systemd user units in AFTER and for the model slot, starts a proxy of its own (hlab-proxy-public) and the relay,
# runs what is missing, and takes both down again. The record check, pages, scores and report go to LAB/jobs/pages/NAME/, the side-by-side pages to
# LAB/jobs/pages/side/AWL_RUN-NAME/. The same command goes on after an interruption. `touch LAB/jobs/stop-NAME` ends it after the
# current task's trials, without loss, and also a wait for the model server or for another Harbor run; remove the file to go on.
# STOP_AFTER=N in front ends it by itself after N finished tasks, those of earlier starts included; the same command without it goes on.
# LAB: the harness-lab checkout with jobs/ and cache/ (default: this one). WEIGHTS: part of the served model file's name.
set -u
cd "$(dirname "$0")/.." || exit 2
unset HLAB_WEB HLAB_WEB_NET HLAB_WEB_OUT HLAB_WEB_BUNDLE # left in a shell, they would filter a run whose rules say nothing of it
usage() { sed -n '4,12s/^# \{0,3\}//p' scripts/local-llm.sh >&2; exit 2; }
[ $# -ge 2 ] || usage
mode=$1 name=$2; shift 2
export LAB=${LAB:-$PWD} HLAB_PROXY_NAME=${HLAB_PROXY_NAME:-hlab-proxy-public} PYTHONDONTWRITEBYTECODE=1
filled=$LAB/scorecard/filled exp=$LAB/scorecard/filled/$name.json pages=$LAB/jobs/pages/$name awl_run=
AB=${AB:-scripts/ab.py} WEB=${WEB:-scripts/web_filter.py} web='' WEIGHTS=${WEIGHTS-UD-Q4_K_XL}
case $mode in
  shakedown) [ $# -ge 2 ] || usage; what=(--set wide20 --harness awl);;
  causes) [ $# -ge 2 ] || usage; awl_run=$2 what=(--tasks "$1" --harness pi --beside "$2"); shift 2;;
  full) web=$LAB/cache/web-filter.json what=(--set tb --web "$web");;
  sample) [ $# -ge 2 ] || usage; what=(--set sample --harness awl);;
  deepswe) what=(--set swe);;
  check) [ $# -ge 2 ] || usage; what=(--set check --harness awl);;
  *) usage;;
esac
# The engine's own arguments, the files it has mounted, and where. No key is written down.
arguments() {
  docker inspect "$(docker ps --format '{{.Names}}' | grep -- '-engine$' | head -1)" \
    --format '{{join .Args " "}} {{range .Mounts}}{{.Source}} {{end}}{{range .Mounts}}{{"\n"}}{{.Source}} -> {{.Destination}}{{end}}' |
    sed -E 's/(--api-key[= ])[^ ]+/\1(removed)/g'
}
lacks() { # FILE: the first thing we want of the engine that its arguments do not have
  for want in "$WEIGHTS" "--temp 1.0" "--top-p 0.95" "--top-k 64"; do grep -qF -- "$want" <<<"$(tr '=' ' ' <"$1")" || { echo "$want"; return; }; done
}
set -o pipefail
mkdir -p "$LAB/cache"
# For the rules. Another engine may still run for the batch before this one, and then the rules say that they do not know.
if [ -n "$WEIGHTS" ] && arguments >"$LAB/cache/server-$name.txt" 2>/dev/null && [ -z "$(lacks "$LAB/cache/server-$name.txt")" ]; then
  what+=(--server "$LAB/cache/server-$name.txt")
fi
[ -z "$web" ] || python3 "$WEB" list "$web" || exit 2
python3 scripts/versus.py "$name" "$@" --lab "$LAB" --setup local-llm --go-on "${what[@]}" || exit 2
[ -z "$web" ] || python3 "$WEB" same "$web" "$exp" || exit 2
if [ -n "${WRITE_ONLY:-}" ]; then
  python3 -c 'import json, sys; print("\n".join("- " + x for x in json.load(open(sys.argv[1]))["rules"]["text"]))' "$exp"
  exit 0
fi

python3 scripts/ready.py --quiet docker || exit 2
for u in ${AFTER:-}; do while systemctl --user is-active -q "$u"; do sleep 5; done; done
until flock -n "$LAB/jobs/wide10.lock" true; do
  [ -n "${told:-}" ] || echo "waiting for the batch that owns the model slot"
  told=1; sleep 10
done
# However it ends, its proxy and relay go: they sit on the model server's Docker network, and the server cannot be started again before
# they have left it. Harbor keeps the model slot until it has cleared up after itself. If another batch has it, or a Harbor run of another
# checkout is alive, that one may use them: their names are the same everywhere on the machine.
own=
down() {
  exec 9>>"$LAB/jobs/wide10.lock"
  if flock -w 240 9 && ! pgrep -f "bin/harbor run" >/dev/null; then
    scripts/record-up.sh --down
    [ -z "$web" ] || scripts/web-up.sh --down
    [ -z "$own" ] || scripts/proxy-up.sh --down
  else
    echo "local-llm: the model slot is in use, so the proxy and the relay were left running" >&2
  fi
  exec 9>&-
}
mkdir -p "$pages"
if [ -n "$WEIGHTS" ]; then
  now=$LAB/cache/server-$name.txt before=/dev/null
  arguments >"$now" || { echo "local-llm: the engine's arguments cannot be read. Is the model started? scripts/ready.py --local-llm" >&2; exit 2; }
  want=$(lacks "$now")
  [ -z "$want" ] || { echo "local-llm: the engine's arguments lack \"$want\" ($now)" >&2; exit 2; }
  [ ! -s "$filled/ab-$name.json" ] || [ ! -s "$pages/server.txt" ] || before=$pages/server.txt
  python3 scripts/server.py same "$now" "$exp" "$before" || exit 2
  cp "$now" "$pages/server.txt"
fi
trap down EXIT
if [ -z "${HLAB_ENV:-}" ]; then
  HLAB_ENV=$LAB/cache/public.env own=1
  HLAB_CTX=262144 HLAB_LAB=$LAB scripts/proxy-up.sh default >"$HLAB_ENV" || { cat "$HLAB_ENV" >&2; exit 2; }
fi
HLAB_ENV=$HLAB_ENV scripts/record-up.sh "$LAB" >"$LAB/cache/recorded-$name.env" || exit 2
[ -z "$web" ] || scripts/web-up.sh "$web" "$LAB" >>"$LAB/cache/recorded-$name.env" || exit 2
set -a
# shellcheck disable=SC1090
. "$LAB/cache/recorded-$name.env"
set +a
[ -z "$web" ] || python3 "$WEB" check || { echo "local-llm: the web filter does not work, so the run does not start" >&2; exit 2; }
python3 -u "$AB" run "$exp" --lab "$LAB"; code=$?
down # now and not after the pages: a run that waits for the slot starts its own under the same names
trap - EXIT
bad=0
python3 scripts/records.py check "$exp" --lab "$LAB" || bad=1
python3 scripts/records.py pages "$exp" --lab "$LAB" || bad=1
python3 scripts/index.py "$exp" --lab "$LAB" >"$pages/scores.md" || bad=1
cat "$pages/scores.md"
python3 scripts/ab.py report "$exp" --lab "$LAB" >"$pages/report.md" || bad=1
[ -z "$awl_run" ] || python3 scripts/side.py "$filled/$awl_run.json" "$exp" --lab "$LAB" || bad=1
echo "the run ended with code $code; everything is in $pages"
[ $bad = 0 ] || echo "local-llm: a record is missing or a page could not be made, see above" >&2
[ "$code" != 0 ] || code=$bad
exit "$code"
