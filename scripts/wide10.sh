#!/usr/bin/env bash
# Run from a user service so the chat can close. No additional inference for scoring.
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:$PATH" HLAB_STAGE=${HLAB_STAGE:-wide10} HLAB_SHA=${HLAB_SHA:-b0041d3}
case $HLAB_STAGE in
  wide10|wide20) count=${HLAB_STAGE#wide};;
  confirm|heldout) count=13;;
  deepswe-sample) count=8;;
  *) exit 2;;
esac
tag=${1:?fresh suffix required}
[[ $tag =~ ^[a-zA-Z0-9_-]+$ ]]
mkdir -p scorecard/filled
exec 9>jobs/wide10.lock
flock -n 9
out=scorecard/filled/$HLAB_STAGE-$tag
mkdir "$out"
echo "$(date -Is) checking configurations" >"$out/status"
grep -Ev '^#|^$' "tasks/$HLAB_STAGE.txt" >"$out/tasks.txt"
printf "%s\n" "${HLAB_CPU:-host}" >"$out/cpu-policy.txt"
agents=(pi oppi goose awl)
if [[ ${2:-all} == awl ]]; then agents=(awl); else [[ ${2:-all} == all ]]; fi
printf "%s\n" "${agents[@]}" >"$out/agents.txt"
printf "%s\n" "$HLAB_SHA" >"$out/awl.sha"
sha256sum "cache/awl-$HLAB_SHA" >"$out/awl.sha256"
for agent in "${agents[@]}"; do
  scripts/light.sh "$agent" "$tag" >"$out/$agent.config"
done
jobs=()
rc=0
for agent in "${agents[@]}"; do
  cmp "$out/tasks.txt" <(grep -Ev '^#|^$' "tasks/$HLAB_STAGE.txt")
  job=jobs/$HLAB_STAGE-glimmer-$agent-$tag
  echo "$(date -Is) starting $agent" | tee -a "$out/status"
  if ! scripts/light.sh "$agent" "$tag" run >"$out/$agent.log" 2>&1; then
    echo "$agent failed, see $agent.log" | tee -a "$out/status"
    rc=1
  fi
  if [[ $agent == awl ]]; then
    python3 scripts/awl_qa.py "${job#jobs/}" "$HLAB_SHA" >"$out/awl-qa.json" || rc=1
  fi
  if [[ -d $job ]]; then
    jobs+=("$job")
    scripts/score.py "${jobs[@]}" --tasks "$out/tasks.txt" >"$out/results.md"
    scripts/score.py "${jobs[@]}" --tasks "$out/tasks.txt" --json >"$out/results.json"
  fi
done
python3 - "$out/results.json" "$count" "${#agents[@]}" <<'PY' || rc=1
import json, sys
rows = json.load(open(sys.argv[1]))["jobs"]
if len(rows) != int(sys.argv[3]) or not all(r["ranked"] and r["tasks_scored"] == int(sys.argv[2]) for r in rows):
    sys.exit("Incomplete coverage. Review the scorecard.")
PY
echo "$(date -Is) finished, exit $rc" | tee -a "$out/status"
exit "$rc"
