# Light baseline

Goal: the same tasks, one attempt, every first-wave harness, so the comparison is the harness. Finish the Glimmer cell before the Qwen4 cell. Job names are `light-glimmer-<agent>` and `light-qwen4-<agent>`.

Start the Glimmer cell only after `03-smoke.md` has a scored Pi job. Start the Qwen4 cell only after the Glimmer light table exists, and only after `01-serve-qwen4.md` says the fast recipe is the one loaded. A mean that mixes the two models is void.

## Task list

Use `tasks/smoke.txt` for the first light pass. Every harness runs those three tasks. A harness that skips one of them is not in the comparison.

After that pass is scored, you may add a wider slice. Name the tasks in `scorecard/filled/` before the first wider job, and run every first-wave harness on that full list. A harness that ran only the original three stays in the three-task table. It does not get a score on the wider table.

Keep `-x qemu-startup -x qemu-alpine-ssh`. Move vision tasks out with `-x` after you have read their `instruction.md`, and list the excluded names on the card.

## How to run

One harness at a time. `ATTEMPTS=1`. Job name `light-<cell>-<agent>`. Order is the first-wave table in `HARNESSES.md`. awl runs last, from `prompts/harnesses/awl.md`, on the same list.

Wait for the job to finish. Fill the scorecard row. Then start the next harness. The server stays up. The URL and the context stay the same.

If an install fails on the version pin, stop that harness. Record the installer error. Do not rerun it on `latest`. The other harnesses continue.

## What light may claim

A table of resolve rates on the named tasks, one attempt each, one model, one serve. The highest rate on three tasks is a lead on those three tasks for that model. The Qwen4 table shows whether the harness order moved. It does not get added to the Glimmer mean.

Light has no headline, because the headline averages Terminal-Bench and DeepSWE. Light has no confidence interval.

## DeepSWE

Leave DeepSWE out of light unless the person asks. If they ask, use the same harnesses, one attempt, and a named subset you write down first. Follow `tasks/deepswe.txt` for the commit and the network label. A DeepSWE light number is its own column.
