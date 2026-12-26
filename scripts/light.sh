#!/usr/bin/env bash
# One serial smoke or light job. Resolve config unless explicitly launched.
set -euo pipefail
cd "$(dirname "$0")/.."
die() { echo "light: $*" >&2; exit 1; }
agent=${1:?expected oppi, goose, pi or awl}
tag=${2:?unique run suffix required}
[[ $tag =~ ^[a-zA-Z0-9_-]+$ ]] || die "the suffix \"$tag\" may hold only letters, digits, _ and -"
stage=${HLAB_STAGE:-smoke}
[[ $stage == smoke || $stage == light || $stage == wide10 || $stage == wide20 || $stage == focus4 || $stage == confirm || $stage == heldout || $stage == deepswe-sample ]] || die "HLAB_STAGE is \"$stage\", not smoke, light, wide10, wide20, focus4, confirm, heldout or deepswe-sample"
case ${HLAB_CPU:-host} in
  host) cpu=(--cpus ignore);;
  task) cpu=();;
  *) echo "HLAB_CPU must be host or task" >&2; exit 2;;
esac
job=$stage-glimmer-$agent-$tag
[[ ! -e jobs/$job && ! -e jobs/proxy/$job.jsonl ]] || { echo "Job already exists" >&2; exit 1; }
case ${3:-check} in
  check) mode=(--print-config);;
  run) mode=(--yes);;
  *) echo "The third argument is check (the default) or run, not \"$3\"" >&2; exit 2;;
esac
needs=(docker harbor model proxy dataset awl)
[[ ${3:-check} == check ]] || needs+=(slot)
[[ $agent == awl ]] || needs+=(--no-awl)
python3 scripts/ready.py --quiet "${needs[@]}"
# The run's own checks, which hold whatever ready.py said.
set -a
source local.env
set +a
[[ $HLAB_MODEL == muse-glimmer-1.5 && $HLAB_CTX == 524288 && $HLAB_EFFORT == xhigh ]] || die "local.env names $HLAB_MODEL, window $HLAB_CTX, effort $HLAB_EFFORT, not muse-glimmer-1.5, 524288, xhigh: scripts/proxy-up.sh xhigh > local.env"
[[ $(harbor --version) == 0.24.0 ]] || die "Harbor is not 0.24.0: uv tool install --force harbor==0.24.0"
docker compose version >/dev/null || die "Docker Compose does not run"
docker inspect hlab-proxy --format '{{join .Args " "}}' | grep -Fq -- "--model $HLAB_MODEL --ctx $HLAB_CTX --reasoning $HLAB_EFFORT" ||
  die "the proxy hlab-proxy does not run with the settings in local.env: scripts/proxy-up.sh xhigh > local.env"
[[ $HLAB_PROXY == "http://$HLAB_PROXY_IP:${HLAB_PROXY_PORT:-18090}" && $OPENAI_API_KEY == local ]] || die "HLAB_PROXY, HLAB_PROXY_IP and OPENAI_API_KEY in local.env do not fit together: scripts/proxy-up.sh xhigh > local.env"
dataset=$PWD/cache/terminal-bench-2-1
pin=d49e28f1e4ddd13d289e85a5f312a66750951932
place=(--extra-docker-compose "$PWD/cache/gateway-net.yaml" -x qemu-startup -x qemu-alpine-ssh)
if [[ $stage == deepswe-sample ]]; then
  dataset=$PWD/cache/deep-swe
  pin=0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea
  # Offline: while the agent runs, the container reaches the proxy and nothing else.
  place=(--extra-docker-compose "$PWD/cache/offline-net.yaml" --allow-agent-host "$HLAB_PROXY_IP")
fi
[[ $(git -C "$dataset" rev-parse HEAD) == "$pin" ]] || die "$dataset is not at $pin"
[[ -z $(git -C "$dataset" status --porcelain) ]] || die "$dataset has local changes"
net=$(sed -n 's/^    name: //p' cache/gateway-net.yaml)
[[ $stage != deepswe-sample ]] || sed "s/@NET@/$net/" compose/offline-net.yaml.in >cache/offline-net.yaml
docker run --rm --network "$net" python:3.13-alpine wget -qO- -T5 "$HLAB_PROXY/run/reach/v1/models" |
  python3 -c 'import json,sys
models=json.load(sys.stdin)["data"]
if len(models)!=1 or models[0]["id"]!="muse-glimmer-1.5" or models[0]["max_model_len"]!=524288:
    sys.exit("Wrong model or context")' || die "a container on $net did not get the right model list from the proxy"
export OPENAI_BASE_URL=$HLAB_PROXY/run/$job/v1
export OPENAI_API_BASE=$OPENAI_BASE_URL
args=(-a "$agent" -m "openai/$HLAB_MODEL")
case $agent in
  pi) args+=(--effort xhigh --ak version=1.2.0 --ak model_api=openai-completions);;
  goose) args+=(--effort max --ak version=v1.63.0 --ak context_limit=524288);;
  oppi)
    export PYTHONPATH=$PWD/scripts
    if [[ ! -f cache/oppi.ts ]]; then
      curl -fsSL --retry 2 https://raw.githubusercontent.com/huggingface/oppi/69332e8895509ca4c76d756fbe5dcd53316d23c3/extension/oppi.ts -o cache/oppi.ts
    fi
    echo '7817c51668c6e237c332b252769cc026767c87a8743bf41a835464c14453a1a7  cache/oppi.ts' | sha256sum -c - >&2
    args=(-a oppi_agent:Oppi -m "openai/$HLAB_MODEL" --effort xhigh --ak version=1.2.0 --ak model_api=openai-completions);;
  awl)
    repo=${AWL_REPO:-$HOME/Dev/awl}
    sha=${HLAB_SHA:-b0041d3}
    [[ $sha =~ ^[0-9a-f]{7,40}$ ]] || die "HLAB_SHA is \"$sha\", not a commit"
    git -C "$repo" diff --exit-code "$sha" -- arena/harbor/awl_agent.py || die "the adapter in $repo is not the one of $sha"
    for var in ${!AWL_@}; do unset "$var"; done
    export PYTHONPATH=$repo AWL_BIN=$PWD/cache/awl-$sha
    "$AWL_BIN" --version | grep -F "($sha)" || die "cache/awl-$sha is not a build of $sha"
    "$(head -1 "$(command -v harbor)" | cut -c3-)" -c 'from arena.harbor.awl_agent import Awl; Awl.name()' || die "Harbor cannot load awl's adapter from $repo"
    export AWL_TB_URL=$HLAB_PROXY/run/$job AWL_TB_MODEL=$HLAB_MODEL AWL_REASONING=xhigh AWL_MAX_TOKENS=0
    args=(-a arena.harbor.awl_agent:Awl);;
  *) echo "No harness \"$agent\": oppi, goose, pi or awl" >&2; exit 2;;
esac
taskfile=tasks/smoke.txt
count=3
if [[ $stage == wide10 ]]; then
  taskfile=tasks/wide10.txt
  count=10
elif [[ $stage == wide20 ]]; then
  taskfile=tasks/wide20.txt
  count=20
elif [[ $stage == focus4 ]]; then
  taskfile=tasks/focus4.txt
  count=4
elif [[ $stage == confirm || $stage == heldout ]]; then
  taskfile=tasks/$stage.txt
  count=13
elif [[ $stage == deepswe-sample ]]; then
  taskfile=tasks/$stage.txt
  count=8
fi
mapfile -t tasks < <(grep -Ev '^#|^$' "$taskfile")
[[ ${#tasks[@]} == "$count" ]] || die "$taskfile holds ${#tasks[@]} tasks, not $count"
for task in "${tasks[@]}"; do
  [[ -f $dataset/tasks/$task/task.toml ]] || die "$dataset has no task $task"
  args+=(-i "$task")
done
harbor run --job-name "$job" --jobs-dir "$PWD/jobs" -p "$dataset/tasks" \
  -n 1 -k 1 -r 2 -e docker "${cpu[@]}" "${place[@]}" "${args[@]}" "${mode[@]}"
