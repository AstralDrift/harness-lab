# Methodology

## The score you climb

The board's headline is the macro-average resolve rate: the mean of the Terminal-Bench 2.1 score and the DeepSWE v1.1 score. Each benchmark score is the mean of per-task scores. Each task score is the mean of its scored attempts. `scripts/score.py` computes exactly this from Harbor's files (`prompts/06-score.md`).

Cost is the board's other axis. Locally it is tokens from the proxy log, plus wall clock. Report tokens per solved task. Do not fold cost into the score.

## Splits

Fix the split once per climb, with a seed, and write it to `climbs/<name>/split.json`:

- Start from the cell: 87 Terminal-Bench tasks (minus the vision tasks in `tasks/vision-check.txt`) and the DeepSWE tasks in `tasks/deepswe.txt`.
- Stratify by benchmark and by difficulty (the board's `benchmarks.json` gives each Terminal-Bench task's stratum).
- **tune:** about 12 tasks, mostly ones some harness solves and the harness under test does not. The proposer sees these.
- **confirm:** about 24 tasks, never shown to the proposer.
- **held-out:** the rest. Used only to accept or reject.

Never move a task between splits during a climb. A new split starts a new climb.

## Noise

- One attempt cannot separate a harness change from rerun noise. Measure the flip rate of the control in the cell: the share of tasks whose result differs between two control runs. Write it into `THEORY.md`.
- Confirm with three attempts per task.
- Interleave: control, candidate, control, in one session, on an idle GPU. Accept only when the candidate beats both controls.
- Compare with the paired bootstrap over tasks: `scripts/score.py CANDIDATE CONTROL --ref CONTROL`. The verdict is `tie` when the 95% interval covers 0. That is the board's rule for its brackets.
- A tie is not a loss. Record it and move on. Three ties in a row is a plateau.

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
