# Methodology

## The score you climb

The board's headline is the macro-average resolve rate: the mean of the Terminal-Bench 2.1 score and the DeepSWE v1.1 score. Each benchmark score is the mean of per-task scores. Each task score is the mean of its scored attempts. `scripts/score.py` computes exactly this from Harbor's files (`prompts/06-score.md`).

Cost is the board's other axis: 70% score against the best harness, 30% cost against the cheapest, by cost per trial. Locally, cost is tokens from the proxy log in units of 1,000 uncached input tokens at in:cached:out = 0.15:0.03:0.5, the ratio the board uses for its own endpoints. Report score and cost separately, then the overall at 100/0, 50/50 and 0/100.

## Splits

`tasks/confirm.txt` and `tasks/heldout.txt` are frozen. `scripts/split.py` holds the rule and reproduces them. smoke, focus4, wide10, wide20 and `tasks/development.txt` are development evidence.

- The proposer sees development tasks only.
- A task that informs a change becomes a development task. Move it out of the frozen list and say so. Never move one the other way.
- Both frozen lists come from Terminal-Bench. DeepSWE has only a sample of 8 tasks, `tasks/deepswe-sample.txt`, and no split.

## Noise

- One attempt cannot separate a harness change from rerun noise. On the public board two attempts of one harness disagree on 9% to 31% of Terminal-Bench tasks, with a median of 20%.
- Pair every trial with one of the control on the same task, close in time, and alternate which goes first. `scripts/ab.py` does this.
- Repeats of one task are not independent. Prefer more tasks to more repeats.
- Fix the schedule first. Looking early, or adding pairs after a good result, makes every interval too narrow.
- The accept rule is in `SKILL.md`. It has to be passed twice, the second time on other tasks. Whole harnesses are compared with `scripts/score.py --ref`, where an interval that covers 0 is a tie, as on the board.

## Same facts every run

- Same model, quant, window, effort and proxy as the cell's light table. The proxy line on each card proves it.
- Same task timeout. Never pass a timeout multiplier other than 1.
- `-n 1`. The server has one slot, and a second trial only splits the timeout.
- The binary under test is a frozen copy built from a commit (`prompts/harnesses/awl.md`). Never point a job at a binary that a build can overwrite.

## Measurement traps

- **Wrong window.** The gateway's `max_model_len` is the trained window. Use the engine log's `n_ctx_slot`.
- **Another session on the GPU.** The model is shared. A job that overlapped another session's requests has unfair timeouts. Check the proxy log for gaps, and check `prompts/00-operator.md` before each job.
- **Infrastructure gaps.** A cancelled or crashed trial is left out, not scored 0. Harbor's own job mean scores it 0, which is why Harbor's mean and `score.py` differ on jobs with gaps.
- **A pass after the timeout.** Harbor still runs the verifier after an agent timeout. 21 of the 148 agent timeouts in awl's recorded Harbor jobs then passed. The board scores the verdict, and so does `score.py`.
- **Cached prompt tokens.** llama.cpp reuses the prompt prefix. Report cached tokens separately. Prompt tokens alone overstate the work.
