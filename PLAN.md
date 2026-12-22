# Plan

What is not built yet, and why. What is built is in the code, `tests/`, and the prompts.

## Order of work

1. Finish the queued awl experiments. Add each to the ledger when it ends.
2. Run one supervised climb step (README.md, "Self-improvement loop"), then climb: one change, paired trials, ledger. Spend the model slot on awl and use the public ladder as the bar.
3. Run the confirm list for awl's combined candidate against its control.
4. At a milestone, run the reference harnesses on Glimmer for a direct baseline: goose, Oppi, OpenCode, mini-swe-agent, OpenHands SDK and Pi beside awl. Start with one attempt on the held-out list. Until then reuse the saved Pi, Oppi and goose jobs.
5. Full Terminal-Bench, then DeepSWE (`tasks/deepswe.txt` lists what it needs), for the closest rivals.
6. After a plateau, the board's own models through a hosted route. The owner starts that.

Every step that sends a completion waits for a free model slot.

## Not built

- A pull request from an accepted change. `scripts/climb.py` proposes, gates, measures and records, and stops there. The owner takes `climbs/NAME/candidates/NNN/candidate.patch` from it.
- awl's end-to-end tests in the climb's gate. It runs build, unit tests, lint and check. Run `tests/e2e.sh` by hand before a pull request.
- An overlay for offline DeepSWE tasks, and board-equivalent adapters for OpenCode and OpenHands SDK. See `tasks/deepswe.txt` and `prompts/harnesses/`.
- The leaderboard manifest (`skills/agent-optimisation/references/publishing.md`).

## Built, not shown to work live

`scripts/climb.py` has run a whole step on awl's real source with a stand-in for the model (`loop --dry-run`), and its tests use made-up programs. Still open:

- whether the local model can write a useful change in the time given;
- a signed-in supervisor call with real evidence (Claude Code has answered one small test call inside the box, the other presets none), and whether Codex's own sandbox starts inside the climb's;
- a trial started by the climb on the GPU, and a climb of several steps.

## Open, for the awl repository

- `arena/tb.sh` takes the window from the gateway's `/v1/models`. On Glimmer that is 1,048,576, the trained window. The engine loaded 524,288. `scripts/proxy-up.sh` reads the engine log instead.
- awl's own Harbor overlay blocks GitHub and Hugging Face hosts inside the task container. `compose/gateway-net.yaml.in` here does not. The board leaves Terminal-Bench online, so this is a choice to make for all harnesses at once, between batches.
