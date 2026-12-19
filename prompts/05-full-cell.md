# Full cell

Run this only when the person asks for a full cell by name, and names the model. Smoke and light for that model come first. A full cell is one model. Glimmer and Qwen4 each get their own headline.

## Terminal-Bench

- Dataset: the pinned clone in `run.md`.
- Tasks: every valid task under `tasks/`, minus `tasks/exclude-from-board-cell.txt`, minus vision tasks you confirmed.
- Attempts: `-k 3`.
- Harnesses: the first wave, same pins and same effort as light.
- Job name: `tb-<cell>-<agent>`.
- `-n 1` and `-r 2`.

Eighty-seven tasks times three attempts times ten harnesses is the upper bound. One slot on this GPU makes that a multi-day job. Run one harness to completion before the next. If you stop halfway, the scorecard says how many tasks finished. Do not average a partial harness against a finished one.

## DeepSWE

After Terminal-Bench for that harness, or as its own later cell. Pin and network rules are in `tasks/deepswe.txt`. The board scores 108 of 113 tasks. Attempts: 3. Job name: `deepswe-<cell>-<agent>`.

A task whose toml says public network is labeled online. Keep online and offline tasks in separate means if both appear.

## Headline

For each harness:

- Terminal-Bench score = unweighted mean of per-task pass rates. A task with one or two scored attempts still counts, on those attempts. A task with none does not, and the harness is not ranked until every task has one.
- DeepSWE score = the same, on the DeepSWE tasks in the cell, with online and offline split if both appear.
- Headline = the mean of those two scores, and only when both exist and both harness rows are complete.
- Reliability = the same means computed only on tasks with three scored attempts of the pinned build. Report how many tasks fell out of it.

## Still a local baseline

Write the local rules from `PROTOCOL.md` at the top of the card. The card does not say the harness placed on the Hugging Face board.
