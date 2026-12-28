# harness-lab

Measures coding-agent harnesses on one local model, and improves awl by experiment. Python 3.12 or newer, standard library only.

- Tests: `tests/run.py`, about 15 seconds; `tests/run.py Steps` runs those whose name holds the text. They need Linux, git and bubblewrap. No GPU, model or Docker. CI runs them and `tests/lint.sh` on every push.
- Before a run: `scripts/ready.py` says what is missing and how to fix it. In awl's sandbox no run can start; it says so too.
- One model, one slot. Before anything that sends a completion, check that no other batch runs. Never change or restart the model server.
- `PROTOCOL.md` holds the rules of a run, `README.md` the commands, `loop.md` how awl improves itself with the local model alone, `PLAN.md` the state, what comes next and what is not built.
- How to turn a failed task into a fix: `PROTOCOL.md`, "Improving awl from a failed task".
- Never open a task's `tests/` or `solution/`, except to diagnose a finished run by the rules in that section. Never put names from `tasks/confirm.txt` or `tasks/heldout.txt` in a prompt, a brief or a change to awl.
- The repository is public. No personal paths, addresses, tokens or credentials in files.
- Commit, push and open pull requests only when the owner asks.

## During a climb

`scripts/climb.py` runs the improvement loop. If you were asked to supervise one, follow `prompts/climb.md`.

- You choose the lever, write the brief and review the diff. The local model writes the change. The scripts judge it.
- Do not edit `scripts/`, `tasks/`, `tests/`, `compose/`, `climbs/` or the dataset cache. The climb records their hashes and refuses to go on when they change.
- Do not edit `scorecard/experiments.jsonl` or an old verdict. A verdict is final, and a first success is `confirm`, not `accepted`. A new idea is a new step.
- Do not write the change to awl yourself, and do not run `scripts/ab.py` or `harbor` beside the climb.
- Read evidence only from the folder that `climb.py status` prints. The rest of the lab holds answers.
