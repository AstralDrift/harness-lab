# Research on awl

Records and small test sets about how awl behaves, moved here from awl's `arena/` on 2026-12-28 (awl commit `e405d31c`, which has their history). None of it is a benchmark score: those are the lab's `scripts/` and `tasks/`.

- `LOG.md`: every experiment on awl up to the move, one dated row each. Read it before you propose a change: never rerun a rejected one without a new reason. New experiments of the lab go into `scorecard/experiments.jsonl`; a run of one of the sets below still gets a row here.
- `notes/`: the longer write-ups that rows cite.
- `gaps/`: 16 small tasks with a trap. Is a noticed gap handled, named, or passed over?
- `fleet/`: 30 situations in which agents failed their person in real sessions.
- `judge/`: 125 commands. Can a model say which may have the network?
- `ablation/`: two experiments on how much text for agents earns its place. They are records: their scripts build from awl commits of that time.
- `stats.py`: intervals and sign tests for the reports.

`LOG.md`, `notes/` and `ablation/` are kept as they were written, so `arena/...` in them means awl's folder at that time. Its task runner (`run.py`, `tasks/`, `evolve.py`, `tb.sh`) went at the same time: look in awl at that commit.

`gaps/` and `fleet/` run awl from `AWL_REPO` (default `~/Dev/awl`): its binary in `zig-out/bin/awl`, its settings table and its scripted model. Each folder's README has the commands. Results go to `research/results/`, which is gitignored. Whatever asks a model waits for a free slot, like every run here.

Checks without a model. CI runs them too, against the awl commit that `.github/workflows/ci.yml` names, so awl's changes never turn this repository red:

```bash
python3 research/test_stats.py
python3 research/test_judge.py
python3 research/test_gaps.py "$AWL_REPO/zig-out/bin/awl"
```
