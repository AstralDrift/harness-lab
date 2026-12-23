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

## STATUS, 2026-12-23: plateau, seven rejected changes since the last accepted one

**Standing.** One accepted change: simple041, 27% less cost at equal solves over 24 pairs. Its interval only just excludes 0, and todo041, a near A/A run, moved by 25% over 12 pairs with nothing to cause it. simpleconfirm043 repeated it on the 13 tasks of the confirm list: 144% more cost, rejected. On wide20, one attempt per task, awl 0.3.0 solved 14 at 815 units per trial and Pi 16 at 517. No current awl build has been run against another harness.

**What limits further gains**, over 180 awl trials (jobs 170 to 353, mixed builds and tasks, long tasks over-represented):

- 77% of the cost is cached context sent again, 16% output, 7% new input. Requests with a prompt over 128K tokens are 44% of the cost.
- Two long tasks, make-mips-interpreter and schemelike-metacircular-eval, are 71% of the cost in 12 of the 180 trials.
- The rejected levers went for small parts: missing commands, less of a long output, servers kept at exit, a checking rule, a literal-values rule. A window cap alone (ctx128-041) cut cost by 46% and lost 2 of 3 pairs.
- One task's cost varies about threefold between its cheapest and dearest run. Twelve pairs show only a large effect.

**Remaining levers, cheapest first**

1. A 128K cap with a summary written by the model: no code, handover043 is queued. If it loses solves, a larger cap (225K, as goose uses).
2. Checklist updates sent with the next action: built, todo043 is queued on tasks that use the checklist.
3. Old tool output dropped or shortened inside a long conversation. Not built. It breaks the prompt cache at the point of the change, so it has to be rare and large.
4. One line for unattended runs: nobody will answer, check the work against the request. One line of prompt, weak evidence.

Rule for the next lever: name the share of cost it goes for before building it, and choose tasks whose saved trials use the feature.

## Not built

- A pull request from an accepted change. `scripts/climb.py` proposes, gates, measures and records, and stops there. The owner takes `climbs/NAME/candidates/NNN/candidate.patch` from it.
- awl's end-to-end tests in the climb's gate. It runs build, unit tests, lint and check. Run `tests/e2e.sh` by hand before a pull request.
- Board-equivalent adapters for OpenCode and OpenHands SDK. See `prompts/harnesses/`.
- The leaderboard manifest (`skills/agent-optimisation/references/publishing.md`).

## Built, not shown to work live

`scripts/climb.py` has run a whole step on awl's real source with a stand-in for the model (`loop --dry-run`), and its tests use made-up programs. Still open:

- whether the local model can write a useful change in the time given;
- a signed-in supervisor call with real evidence (Claude Code has answered one small test call inside the box, the other presets none), and whether Codex's own sandbox starts inside the climb's;
- a trial started by the climb on the GPU, and a climb of several steps.

The DeepSWE sample (README.md, "DeepSWE sample") has run end to end with a stand-in for the model. Still open: any run on Glimmer, and Pi, Oppi or goose on it. They install inside the container before the network closes, which was not tried.

The public local model board's setup (README.md, "Against the public local model board") has run end to end only with stand-ins for Harbor, Docker, awl and the model. Still open: Pi 1.10.0 and awl's adapter in a real container under it, the second try after a real failure of the proxy or the engine, the engine's real arguments in the rules, and whether Pi 1.10.0's defaults are the ones that `scripts/versus.py` lists. README.md, "Before the first run", has the commands.

## Open, for the awl repository

- `arena/tb.sh` takes the window from the gateway's `/v1/models`. On Glimmer that is 1,048,576, the trained window. The engine loaded 524,288. `scripts/proxy-up.sh` reads the engine log instead.
- awl's own Harbor overlay blocks GitHub and Hugging Face hosts inside the task container. `compose/gateway-net.yaml.in` here does not. The board leaves Terminal-Bench online, so this is a choice to make for all harnesses at once, between batches.
