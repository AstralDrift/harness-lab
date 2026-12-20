#!/usr/bin/env bash
# One serial light job. Resolve config unless explicitly launched.
set -euo pipefail
cd "$(dirname "$0")/.."
agent=${1:?expected mini-swe-agent, goose, pi, cline-cli or awl}
tag=${2:?unique run suffix required}
[[ $tag =~ ^[a-zA-Z0-9_-]+$ ]]
job=light-glimmer-$agent-$tag
[[ ! -e jobs/$job && ! -e jobs/proxy/$job.jsonl ]] || { echo "Job already exists" >&2; exit 1; }
case ${3:-check} in
  check) mode=(--print-config);;
  run) mode=(--yes);;
  *) exit 2;;
esac
set -a
source local.env
set +a
[[ $HLAB_MODEL == muse-glimmer-1.5 && $HLAB_CTX == 524288 && $HLAB_EFFORT == xhigh ]]
[[ $(harbor --version) == 0.24.0 ]]
docker compose version >/dev/null
docker inspect hlab-proxy --format '{{join .Args " "}}' | grep -Fq -- "--model $HLAB_MODEL --ctx $HLAB_CTX --reasoning $HLAB_EFFORT"
[[ $HLAB_PROXY == "http://$HLAB_PROXY_IP:${HLAB_PROXY_PORT:-18090}" && $OPENAI_API_KEY == local ]]
dataset=$PWD/cache/terminal-bench-2-1
[[ $(git -C "$dataset" rev-parse HEAD) == d49e28f1e4ddd13d289e85a5f312a66750951932 ]]
[[ -z $(git -C "$dataset" status --porcelain) ]]
net=$(sed -n 's/^    name: //p' cache/gateway-net.yaml)
docker run --rm --network "$net" python:3.13-alpine wget -qO- -T5 "$HLAB_PROXY/run/reach/v1/models" |
  python3 -c 'import json,sys
models=json.load(sys.stdin)["data"]
if len(models)!=1 or models[0]["id"]!="muse-glimmer-1.5" or models[0]["max_model_len"]!=524288:
    sys.exit("Wrong model or context")'
export OPENAI_BASE_URL=$HLAB_PROXY/run/$job/v1
export OPENAI_API_BASE=$OPENAI_BASE_URL
args=(-a "$agent" -m "openai/$HLAB_MODEL")
case $agent in
  pi) args+=(--effort xhigh --ak version=1.2.0 --ak model_api=openai-completions);;
  goose) args+=(--effort max --ak version=v1.63.0 --ak context_limit=524288);;
  mini-swe-agent) args+=(--ak version=2.4.6
    --ak 'config={"model":{"model_kwargs":{"reasoning_effort":"xhigh"}}}'
    --ak 'litellm_model_registry={"muse-glimmer-1.5":{"max_input_tokens":524288,"litellm_provider":"openai","supports_reasoning":true}}');;
  cline-cli) args+=(--effort xhigh --ak cline_version=3.0.74 --ae CLINE_TRUST_WORKSPACE=1);;
  awl)
    repo=${AWL_REPO:-$HOME/Dev/awl}
    sha=${HLAB_SHA:-b0041d3}
    [[ $sha =~ ^[0-9a-f]{7,40}$ ]]
    git -C "$repo" diff --exit-code "$sha" -- arena/harbor/awl_agent.py
    for var in ${!AWL_@}; do unset "$var"; done
    export PYTHONPATH=$repo AWL_BIN=$PWD/cache/awl-$sha
    "$AWL_BIN" --version | grep -F "($sha)"
    "$(head -1 "$(command -v harbor)" | cut -c3-)" -c 'from arena.harbor.awl_agent import Awl; Awl.name()'
    export AWL_TB_URL=$HLAB_PROXY/run/$job AWL_TB_MODEL=$HLAB_MODEL AWL_REASONING=xhigh AWL_MAX_TOKENS=0
    args=(-a arena.harbor.awl_agent:Awl);;
  *) exit 2;;
esac
mapfile -t tasks < <(grep -Ev '^#|^$' tasks/smoke.txt)
[[ ${#tasks[@]} == 3 ]]
for task in "${tasks[@]}"; do
  [[ -f $dataset/tasks/$task/task.toml ]]
  args+=(-i "$task")
done
harbor run --job-name "$job" --jobs-dir "$PWD/jobs" -p "$dataset/tasks" \
  -n 1 -k 1 -r 2 -e docker --extra-docker-compose "$PWD/cache/gateway-net.yaml" \
  -x qemu-startup -x qemu-alpine-ssh "${args[@]}" "${mode[@]}"
