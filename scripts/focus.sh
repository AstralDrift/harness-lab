#!/usr/bin/env bash
# Four development tasks on one frozen awl build. Only "run" starts inference.
set -euo pipefail
cd "$(dirname "$0")/.."
tag=${1:?fresh tag required}
mode=${2:-check}
[[ $tag =~ ^[a-zA-Z0-9_-]+$ && ( $mode == check || $mode == run ) ]]
export HLAB_STAGE=focus4
export AWL_REPO=${AWL_REPO:-$HOME/Dev/awl}
sha=$(git -C "$AWL_REPO" rev-parse --short HEAD)
export HLAB_SHA=$sha
[[ -z $(git -C "$AWL_REPO" status --porcelain) ]]
if [[ $mode == check ]]; then
  exec scripts/light.sh awl "$tag-1" check
fi
exec 9>jobs/wide10.lock
flock -n 9 || { echo "Another batch owns the model slot" >&2; exit 1; }
out=scorecard/filled/focus4-$tag
mkdir -p scorecard/filled
mkdir "$out"
cp tasks/focus4.txt "$out/tasks.txt"
printf "%s\n" "${HLAB_CPU:-host}" >"$out/cpu-policy.txt"
git -C "$AWL_REPO" rev-parse HEAD >"$out/commit"
sha256sum "cache/awl-$sha" >"$out/binary.sha256"
jobs=()
for i in 1 2 3; do
  [[ $(git -C "$AWL_REPO" rev-parse HEAD) == "$(cat "$out/commit")" ]]
  [[ -z $(git -C "$AWL_REPO" status --porcelain) ]]
  cmp "$out/tasks.txt" tasks/focus4.txt
  sha256sum -c "$out/binary.sha256"
  job=focus4-glimmer-awl-$tag-$i
  echo "$(date -Is) starting $job" | tee -a "$out/status"
  scripts/light.sh awl "$tag-$i" run >"$out/$i.log" 2>&1
  python3 scripts/awl_qa.py "$job" "$sha" >"$out/$i.json"
  jobs+=("$job")
done
python3 scripts/repeat.py "$sha" "${jobs[@]}" | tee "$out/results.txt"
echo "$(date -Is) finished" | tee -a "$out/status"
