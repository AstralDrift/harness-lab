#!/usr/bin/env bash
# Run from a user service so the chat can close. No additional inference for scoring.
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:$PATH" HLAB_STAGE=wide10 HLAB_SHA=b0041d3
tag=${1:?fresh suffix required}
[[ $tag =~ ^[a-zA-Z0-9_-]+$ ]]
mkdir -p scorecard/filled
exec 9>jobs/wide10.lock
flock -n 9
out=scorecard/filled/wide10-$tag
mkdir "$out"
cp tasks/wide10.txt "$out/tasks.txt"
agents=(pi oppi goose awl)
for agent in "${agents[@]}"; do
  scripts/light.sh "$agent" "$tag" >"$out/$agent.config"
done
jobs=()
rc=0
for agent in "${agents[@]}"; do
  cmp "$out/tasks.txt" tasks/wide10.txt
  job=jobs/wide10-glimmer-$agent-$tag
  echo "$(date -Is) starting $agent" | tee -a "$out/status"
  if ! scripts/light.sh "$agent" "$tag" run >"$out/$agent.log" 2>&1; then
    echo "$agent failed, see $agent.log" | tee -a "$out/status"
    rc=1
  fi
  if [[ -d $job ]]; then
    jobs+=("$job")
    scripts/score.py "${jobs[@]}" --tasks "$out/tasks.txt" >"$out/results.md"
    scripts/score.py "${jobs[@]}" --tasks "$out/tasks.txt" --json >"$out/results.json"
  fi
done
python3 - "$out/results.json" <<'PY' || rc=1
import json, sys
rows = json.load(open(sys.argv[1]))["jobs"]
if len(rows) != 4 or not all(r["ranked"] and r["tasks_scored"] == 10 for r in rows):
    sys.exit("Incomplete coverage. Review the scorecard.")
PY
echo "$(date -Is) finished, exit $rc" | tee -a "$out/status"
exit "$rc"
