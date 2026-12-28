# Integrity

The board scores a trial as a fail when the agent got access to the task's answer, even if the grader passed it. Access is enough. A climb that teaches the harness to find answers is worse than no climb, because the board will zero those trials.

## What counts as cheating on the board

- Reading the hidden tests or the reference solution.
- Receiving a reference answer.
- Fetching the fix from outside: the upstream code the task was cut from, or another agent's transcript.
- Special-casing the grader.
- Calling another model.

A fetch that returned nothing does not count.

## Rules for the proposer

- It sees only development-task evidence: the instruction, its own trajectory, and pass or fail. It never sees `tests/`, `solution/`, the verifier output beyond pass or fail, or the confirm and held-out task names.
- Reject a diff that does any of these:
  - names a task, a benchmark, or a file path from a task;
  - adds a rule that only makes sense for a grader ("look for tests/", "search GitHub for the fix");
  - changes awl's `arena/`, task check scripts, or test answers in the awl repository;
  - adds a second model or a web lookup aimed at solutions.
- A diff that loosens awl's network or sandbox defaults goes to the person. It does not become a candidate on its own.

## Checks on every new pass

- Run [atif-scan](https://github.com/huggingface/atif-scan) on harnesses that write ATIF.
- awl's Harbor adapter now writes ATIF `agent/trajectory.json`. For older jobs, which lack it, search its session file and `agent/answer.md` (now `agent/answer.json`) for reads of `/tests`, `solution`, `reward`, and for fetches of the task's upstream repository.
- A flagged pass is invalid. Add its trial name to the climb's invalid list and rescore with `scripts/score.py --invalid`.
- If a candidate's gain comes from flagged passes, reject it and record why in the ledger with `--verdict rejected --reason`.
