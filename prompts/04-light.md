# Light baseline

Use the Glimmer runner in README.md after Pi smoke.

## Task list

Use `tasks/smoke.txt` for the first light pass. Every harness runs those three tasks. A harness that skips one of them is not in the comparison.

After that pass is scored, you may add a wider slice. Name the tasks in `scorecard/filled/` before the first wider job, and run every first-wave harness on that full list. A harness that ran only the original three stays in the three-task table. It does not get a score on the wider table.

Keep `-x qemu-startup -x qemu-alpine-ssh`. Move vision tasks out with `-x` after you have read their `instruction.md`, and list the excluded names on the card.

## How to run

One harness at a time. `ATTEMPTS=1`. Job name `light-<cell>-<agent>`. Order is the first-wave table in `HARNESSES.md`. awl is the final row, from `prompts/harnesses/awl.md`, on the same list.

Wait for the job to finish. Fill the scorecard row. Then start the next harness. The server stays up. The URL and the context stay the same.

If an install fails on the version pin, stop that harness. Record the installer error. Do not rerun it on `latest`. The other harnesses continue.

## What light may claim

A table of resolve rates on the named tasks, one attempt each, one model, one serve. The highest rate on three tasks is a lead on those three tasks for that model.

Light has no headline, because the headline averages Terminal-Bench and DeepSWE. Light has no confidence interval.

## DeepSWE

Leave DeepSWE out of light unless the person asks. If they ask, use the same harnesses, one attempt, and a named subset you write down first. Follow `tasks/deepswe.txt` for the commit and the network label. A DeepSWE light number is its own column.
