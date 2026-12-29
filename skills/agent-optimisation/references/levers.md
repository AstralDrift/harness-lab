# Harness levers

Ordered by expected payoff on a local reasoning model with one slot. Each lever lists what it changes and the evidence so far. Evidence comes from awl's log of experiments (dated rows) unless it says otherwise. Add a line to a lever after every verdict: date, cell, tier, numbers, verdict.

"General" levers apply to any harness. "awl" levers name awl settings.

## 1. Finishing the task (general)

The most common local failure is a run that stops early or leaves a sibling bug.

- **Root-cause line in the system prompt.** awl `AWL_ROOTCAUSE`, now the default.
  - 2026-11-03, Qwen3.8-27B, arena t3 x3: 30/30 against 28/30 stock, with 9% more time and 11% more prompt tokens. Kept.
- **Check-your-work note at the first final reply.**
  - 2026-11-03, same cell: flaky 8/10 against 10/10, and about 2x slower. Dropped. The note fired every run, and the model checked the wrong thing.
- **Notes looked up before the work.** awl lists what the task leaves unclear, answers each point apart from the work, and gets the answers below the task. Not in awl.
  - 2026-12-28, Glimmer xhigh, DeepSWE tasks awl had failed, first form (each point looked up in the task, the project or its libraries, or handed on as undecided): 17 tasks in 1 to 3 rounds, stopped early, 31 pairs of whole runs, solves 11 against 11. On three tasks a wrong note was built into the solution and cost the same hidden test in every round. Rejected.
  - 2026-12-28, second form (an answer stands only with a sentence of the task that a second reader finds enough), read against the hidden tests of 8 of those tasks, no whole runs: 57 of 324 questions got an answer that stood. Tests cover 41 of the 57 and refuse none. It settled about 37 of 117 claims, and the mark set beforehand was 59. Rejected.
  - Why: of the 12 decisions that had failed these tasks (counted by one reader who knew the causes), the 57 answers settled none. 4 were never asked, 4 cannot be settled from the task's text, 4 can but were left open. In 2 of those 4 the first reader was right and the second threw the answer out. Being stricter or laxer about evidence reaches at most those 4.
  - Try it again only with a new way to find the question that decides, for example from the finished code and the checks that were run. That is an idea, not a result.
- **A judge before a repair.** After the work, a fresh session of the same model sees one proposed change and says whether the present or the changed behaviour is required, or that neither is settled. The change is applied only when it is approved in both of two rounds. Not in awl. All tests: Glimmer xhigh, awl v0.10.0, known DeepSWE solutions, the judge alone, no whole runs.
  - 2026-12-29, the 10 real faults found in ten randomly drawn failed tasks (9 of them had one), each offered as the fix and as the way back, 2 rounds, place and both behaviours supplied by us: of the 8 faults that the evidence at hand settles, 7 right in both directions; 1 of all 10 ways back let through. A three-step version of the question did exactly as well and was dropped, because it had to be better by 2 faults. One fault that the task leaves open was judged wrong 8 of 8 times with one and the same sensible reason: asking again does not help against a shared premise.
  - 2026-12-29, the same plain question on 18 changes the model had made itself (3 faults, 2 tasks, 12 distinct changes), without our description: 7 of 8 useful changes kept, 5 of 6 harmful ones let through (4 of the 5 are the same change; by distinct change 5 of 6 and 2 of 3), 33 of 36 answers for the change, never "not settled". No better than applying all of them (8 of 18 solutions pass before, 10 after either way). On one fault it approved opposite changes, each with words of the task. Rejected. The good score on real faults with reversals and descriptions made by us did not carry over. Who made the change and whether it was described both differ between the two tests, so which of them made the difference is open.
  - Trap in building such pairs: a correct version made by hand kept a helper that nothing used any more, and all 4 repair runs that broke it named that helper as their evidence. With the helper gone the judge still approved that change every time. Whether the repair runs would have made it without the helper is not known. Remove what a hand repair leaves behind before counting harm.
- **Judging a situation blind.** A fresh session predicts what must happen in a situation before it sees what the code does; the two are compared afterwards. Not in awl.
  - 2026-12-28 and 29, Glimmer xhigh, one known DeepSWE task: on its one deciding point, in 4 failed solutions asked twice, 7 of 8 predictions right and 1 left open. On one correct solution it took 2.9 hours for 45 situations and raised 3 separate false points, 2 from how the situation or the record was passed on, 1 from its reasoning. Stopped as too expensive after 1 of 3 correct solutions: incomplete against its own rule, neither passed nor failed.
- **A finish gate that runs the task's own visible checks before stopping.** Not measured in awl yet. The board lists "ompi (finish gate)" as a separate harness entry, so the lever exists upstream.

## 2. Context (general)

- **Fresh context plus a session view, against an LLM-written summary.** awl `AWL_CTX_MODE=fresh` (default) or `compact`.
  - 2026-10-31, Qwen3.8-27B: equal pass rate (27/27, recall 7/7), faster (recall 56 s against 183 s), fewer tokens. A full Terminal-Bench confirmation is still open.
- **Window the harness is told.** The gateway reports the trained window (1,048,576 for Glimmer), not the loaded slot (524,288). A harness told the trained window plans compaction past the real end. Fix the number first (`scripts/proxy-up.sh` does), then measure compaction.
- **Replaying earlier reasoning.** awl `AWL_KEEP_REASONING=N`.
  - 2026-10-31, Qwen3.8-27B medium: no difference on t4 (20/20 both). Qwen thought about 90 tokens per turn there. Retest on Glimmer at `xhigh`, where reasoning is long.

## 3. Reply limit and thinking (general)

- **No harness-invented reply cap.** A cap below the model's longest reply cuts heavy thinkers. The board removes such caps. The awl baseline runs with `AWL_MAX_TOKENS=0` (`prompts/harnesses/awl.md`).
- **Thought cut-off.** awl `AWL_THINK_MAX=N` stops a reply that has thought past N tokens and asks for action without thinking. It cut one first think from about 16 min to about 3 min on a 33B model. Effect on the pass rate: not measured.
- **Repeat guard.** awl `AWL_REPEAT`, on by default. It stops a looping reply. It matters more without a reply cap.

## 4. Tools and edit format (general)

- **Parallel tool calls.**
  - 2026-12-13: 41 of 498 replies had more than one call. Running them in parallel would have saved 839 ms over 20 replies. Dropped as not worth it.
- **Edit format** (whole file, search and replace, patch). The board has "Codex (apply_patch tool)" as its own entry. Not measured in awl.
- **Web access.** opencode's lead in awl's 2026-12 comparison was mostly one task solved by reading a format spec on the web. awl asks before the network. In a headless Harbor run nobody answers, so check what awl does in `-p` mode before measuring.

## 5. Time outside the model (awl)

- **HTTP keep-alive and TCP_QUICKACK.** 2026-12-13: a 40 ms stall per request on kept connections was removed. This lever is done.
- At one request at a time, time outside the model is small next to generation. Rank time levers low unless the cell's timeouts say otherwise.

## 6. Instructions the harness loads (general)

- **"Start with the simplest solution that meets the stated requirements."** One line in awl's system prompt.
  - 2026-12-22, Glimmer xhigh, 24 pairs on 10 development tasks: cost down 27%, solves 19 against 19. Accepted as a cost win. The extra pairs were chosen as results came in, so the interval is optimistic (`simple041` in the ledger).
- **"Test an input that should remain unchanged."** Added to the same prompt for transformation tasks.
  - 2026-12-22, same cell, 6 pairs on 2 tasks: cost up 7%, solves 2 against 3. Rejected, no gain shown (`preserve041`).
- **"Run the exact commands the request shows, names included."** Added to the same prompt for service tasks.
  - 2026-12-22, same cell, 8 pairs on 6 tasks: cost up 55%, solves 7 against 6. Rejected, no cost saving shown: the 95% interval reaches 0 (`literal041`).

- **Less but better text.**
  - 2026-12-09: AGENTS.md and PLAN.md at three sizes.
  - The facts-only system prompt passed 26/40 on Terminal-Bench 2.0, like the old prompt, with three more timeouts.
