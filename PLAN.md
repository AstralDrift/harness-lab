# Plan

Where things stand, what comes next, and what is not built. What is built is in the code, `tests/`, and the prompts.

## State, 2026-12-29

**Goal.** More solved tasks first, then fewer regressions, then cost, then time.

**awl.** One run of DeepSWE v1.0 solved 72 of 113 tasks. What the 41 misses came from, as read by hand afterwards:

| Cause | Misses |
|---|---:|
| saw the unclear point and guessed | 17 |
| had its own test run, which did not catch the mistake | 8 |
| never thought of it, or slipped | 8 |
| relied on a wrong fact | 6 |
| a clash of test names | 1 |
| probably not awl's fault | 1 |

**Evidence for single decisions did not lead to more solved tasks.** On 8 decisions that awl had wrong and 11 it had right, a separate lookup fixed 4, 5 and 5 of the 8 in three tries, and turned 1 of the 11 wrong in the one try on them. Handed over as notes before whole runs, it solved 11 of 31, and awl without notes 11 of 31. A stricter form settled none of the decisions that had failed the tasks ([levers.md](skills/agent-optimisation/references/levers.md), "Notes looked up before the work"). **The next lead is not chosen.** The two tests that followed on the desktop gave none. Judging a situation without seeing what the code does was stopped as too expensive, incomplete against its own rule. A judge that approves or refuses a repair after the work was rejected: it let through 5 of 6 harmful changes the model had made itself, 2 of 3 by distinct change (levers.md, "Judging a situation blind" and "A judge before a repair").

**The loop.** [loop.md](loop.md) says how to start it. It goes from a recorded miss to an accepted change over four rungs, with the local model alone. All of it has run with stand-ins for the model and for Harbor. Live, the older climb has done one step: the local model's change failed lint after one repair. No climb has reached a live trial.

**Earlier work aimed at cost.** One change was accepted (simple041, 27% less cost at equal solves), seven were rejected after it, and a repeat on other tasks did not confirm it. `scripts/ledger.py show` has them. Cost levers wait until solves stop rising.

## Order of work

1. Choose the lead; the two tests on the desktop are over, one rejected, one stopped incomplete. The decision rungs of the loop rest on the idea that a right decision solves the task. In the first round of whole runs, 4 of the 8 deciding points that were built right with notes still ended in a failed task, 3 of them because another note was wrong. So a right decision alone was not shown to be enough; look at those rungs again first.
2. Record the misses, and register the decisions with their answers (loop.md, "Prepare").
3. Dry run, then one live step of the loop. Look at where it ends before starting a second.
4. Collect the changes with better odds, and test them together as one [frozen bundle](discovery.md).
5. At a milestone: reference harnesses on Glimmer beside awl, then the full benchmarks. After a plateau, the board's own models through a hosted route. The owner starts both.

Every step that sends a completion waits for a free model slot.

## What did not help, so that nobody tries it again without a new reason

Small numbers from one model: leads, not laws.

- Asking the same model again without new evidence: 1 of 10 fixed.
- Joining two solutions of a task: 0 of 5 when both were wrong.
- A list of doubts kept by awl: 11 of 21 tasks solved without it, 11 and 10 with two versions of it, for 40 to 60% more tokens.
- An extra field for the expected result: ignored 12 of 12 times.
- For cost: a hint about missing commands, less of a long output, servers kept at exit, a checking rule, a literal-values rule. A 128K window cut cost by 46% and lost 2 of 3 pairs.

## Weak points of the loop

- **Few changes will be accepted.** By the simulation in discovery.md a true gain of 10 points is accepted in 14% of campaigns, a gain of 3 points in 2%. That is why better odds are kept for a bundle.
- **The one-use decisions are used once per frozen change, not once.** Each new change is asked them again, and the history tells the next proposal that the decisions stopped the last one, though not which set. Over many steps they turn into development data. Renew them now and then.
- **The repair check is two old bugs, one try each.** A new awl that misses one of them by bad luck is not kept.
- Decisions must be put as yes or no, and awl looks them up apart from the work. A change that acts only during a whole run needs `skip`.

## Not built

- A step that hands awl the right decision in a whole run. The desktop does it by hand.
- A pull request from a change that the loop accepted. The owner takes `climbs/NAME/candidates/NNN/candidate.patch`.
- awl's end-to-end tests in the gate, which runs build, unit tests, lint and check. Run `tests/e2e.sh` by hand before a pull request.
- Board-equivalent adapters for OpenCode and OpenHands SDK. See `prompts/harnesses/`.
- The leaderboard manifest (`skills/agent-optimisation/references/publishing.md`).

## Built, not shown to work live

- The loop: whether the local model writes a useful change in the time given, whether it answers the roles in the form asked for, and a decision looked up by the real awl in its box.
- A signed-in supervisor call with real evidence for the older climb (Claude Code has answered one small test call inside the box, the other presets none), and whether Codex's own sandbox starts inside the climb's.
- Any DeepSWE v1.1 run on Glimmer, and Pi, Oppi or goose on it. They install inside the container before the network closes, which was not tried.
- Of the board setup (README.md, "Against the public local model board"), what the one DeepSWE v1.0 run did not touch, above all the second try after a real failure of the proxy or the engine.

## Open, for the awl repository

- `arena/tb.sh` takes the window from the gateway's `/v1/models`. On Glimmer that is 1,048,576, the trained window. The engine loaded 524,288. `scripts/proxy-up.sh` reads the engine log instead.
- awl's own Harbor overlay blocks GitHub and Hugging Face hosts inside the task container. `compose/gateway-net.yaml.in` here does not. The board leaves Terminal-Bench online, so this is a choice to make for all harnesses at once, between batches.
