# Harness levers

Ordered by expected payoff on a local reasoning model with one slot. Each lever lists what it changes and the evidence so far. Evidence comes from awl's `arena/LOG.md` (dated rows) unless it says otherwise. Add a line to a lever after every verdict: date, cell, tier, numbers, verdict.

"General" levers apply to any harness. "awl" levers name awl settings.

## 1. Finishing the task (general)

The most common local failure is a run that stops early or leaves a sibling bug.

- **Root-cause line in the system prompt.** awl `AWL_ROOTCAUSE`, now the default.
  - 2026-11-03, Qwen3.8-27B, arena t3 x3: 30/30 against 28/30 stock, with 9% more time and 11% more prompt tokens. Kept.
- **Check-your-work note at the first final reply.**
  - 2026-11-03, same cell: flaky 8/10 against 10/10, and about 2x slower. Dropped. The note fired every run, and the model checked the wrong thing.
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
  - 2026-12-09: AGENTS.md and PLAN.md at three sizes. See awl's `arena/notes/2026-11-01-less-but-better.md`.
  - The facts-only system prompt passed 26/40 on Terminal-Bench 2.0, like the old prompt, with three more timeouts.
