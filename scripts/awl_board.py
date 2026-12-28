"""awl's own adapter (arena/harbor/awl_agent.py) with the public local model board's preparation of the task and its end."""
import asyncio
import contextlib

from arena.harbor.awl_agent import Awl as AwlAgent

import board_setup
import web_filter

STOP_SECONDS, WAIT_SECONDS = 20, 30  # for the command in the container, and for all of it: Docker may not answer at all
# Bash alone, since an image may lack ps and pkill. Harbor starts awl with `docker exec`, so awl's shell has the parent 0 as the main process
# has. awl's are that shell, all below it, and what lost its parents after that shell began: the main process, 1, is then its parent.
STOP = r"""
scan() { # the parent and the start of every living process
  up=() born=()
  for d in /proc/[0-9]*; do
    s=; { read -r -d '' s <"$d/stat"; } 2>/dev/null
    set -- ${s##*) }
    [[ ${1:-Z} == [ZX] ]] || { up[${d#/proc/}]=$2; born[${d#/proc/}]=${20}; }
  done
}
ours() {
  local p=$1 i
  for ((i = 0; i < 1000; i++)); do
    [[ $p == "$awl" ]] && return
    case ${up[p]:-0} in
      0) return 1;;
      1) ((born[p] >= since)); return;;
    esac
    p=${up[p]}
  done
  return 1
}
hit() { # SIGNAL: whether anything of awl's was left to get it
  local p left=1
  scan
  for p in "${!up[@]}"; do ours "$p" && { kill "-$1" "$p"; left=0; }; done 2>/dev/null
  return $left
}
awl=
scan
for p in "${!up[@]}"; do
  ((up[p] == 0 && p != 1 && p != $$)) || continue
  while IFS= read -r -d '' word; do [[ $word == */installed-agent/awl* ]] && awl=$p; done <"/proc/$p/cmdline"
done 2>/dev/null
[[ -n $awl ]] || { echo "awl's shell is not there"; exit 1; }
since=${born[awl]}
hit TERM
gone() { hit "$1" || { sleep 0.1; hit "$1"; } && return 1; return 0; } # looked at twice: a process whose parent ends in the middle of a look is missed
for i in {1..20}; do sleep 0.1; gone 0 && exit 0; done
for i in {1..20}; do gone KILL && exit 0; sleep 0.1; done
exit 1
"""


class Awl(board_setup.NoHistory, AwlAgent):
    @web_filter.filtered
    async def run(self, instruction, environment, context):
        """At its time limit awl is stopped with everything it started. Harbor ends only its own `docker exec` client there, and the grader
        starts at once in the same container: awl went on asking the model and changing files under it. The board's runner
        stops its agent too, but only the process group of the agent's command."""
        try:
            await super().run(instruction, environment, context)
        except asyncio.CancelledError:
            # cwd: the task's own folder may be gone by now. wait() raises nothing of the stop's, and does not pass a second cancellation on to it.
            stop = asyncio.ensure_future(self.exec_as_root(environment, command=STOP, cwd="/", timeout_sec=STOP_SECONDS))
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.wait({stop}, timeout=WAIT_SECONDS)
            if not stop.done() or stop.cancelled() or stop.exception():
                self.logger.warning("awl may still run in the container: the stop at the time limit did not end well")
            raise
