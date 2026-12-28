# Start the self-improvement loop

awl improves itself here: a missed task gives the cause, the local model changes awl, and scripts alone measure and decide. It needs no cloud model. It never merges, never touches the model server and never starts a paid request.

| Rung | What runs | Passes when | Time on the GPU |
|---|---|---|---|
| a | awl's build, tests, lint and check | all pass, with up to `--max-repairs` repairs | none, but the writing takes up to 45 min a round |
| b | saved decisions, unchanged against changed awl: first the development set, then the one-use set | at least `min_fixed` fixed, and every decision that awl had right before is right | about 1.5 min per lookup, two per decision |
| c | whole runs of the missed tasks, unchanged against changed awl | wins less losses reach `min_wins` | about 17 min per pair |
| d | the [frozen check](discovery.md): all of list A, then all of list B, which hold solved tasks too | the fixed rule, then a review | about 17 min per pair, up to three looks at B |

Marks are fixed at `init`. A rung ends as soon as its mark is out of reach. A step ends as **fix**, **better odds** (kept for a later bundle), **no difference** or **harm**; **not measured** means that it broke off without an answer: it failed rung a, a trial is missing, the model server was started again, or the same change used its one-use set before. **Blocked by review** means a gain that the reviewer refused.

After rung d the old and the new awl each repair the same past bugs of awl. A new one that lost a repair is not kept. Otherwise it writes the next change. `init` proves that those bugs can still be built and that their tests fail.

## Prepare

Everything here is private and stays in `climbs/` or outside the repository. Never use tasks of `tasks/confirm.txt` or `tasks/heldout.txt`.

1. **Two lists of tasks**, A and B, without a shared task: at least 6 each, one name per line. Related tasks belong in the same list. The missed tasks are in A. DeepSWE needs the v1.1 checkout (README.md, "DeepSWE development climbs").
2. **One record per miss.** Whoever read the graders' tests writes only the first file, in plain words:

   ```bash
   echo '{"behavior": "Empty groups were dropped from the summary."}' > behavior.json
   echo '{"decision": "Took an empty group for an error.", "known": "Had read the current code, not the changelog.", "cause": "guess", "confidence": "medium"}' > analysis.json
   python3 scripts/misses.py jobs/JOB/TRIAL/result.json behavior.json analysis.json
   ```

   Causes: `guess`, `weak-test`, `oversight`, `wrong-fact`, `collision`, `external`, `unknown`. The record is `climbs/private/misses/ID.json`. Digits, code, quoted values and words shared with the hidden tests are refused.
3. **Decisions** that awl had wrong, and some it had right, as yes-or-no questions. `project` is a plain export of the project before the work, without `.git`. The answer never reaches a model.
4. **One file for the climb**, `ladder.json`:

   ```json
   {"misses": ["climbs/private/misses/ID.json"],
    "solved": ["jobs/JOB/TRIAL/result.json"],
    "min_fixed": 2, "min_wins": 2,
    "cases": [{"task": "a-task-of-A", "split": "dev", "project": "/path/to/export", "question": "Does an empty group belong in the summary?",
               "answer": "yes", "was_right": false}]}
   ```

   `split` is `dev` or `once`, never both for one task. Every missed task needs a `dev` decision. Each set needs decisions that awl had right, with both answers, so that always saying yes cannot pass. For a change that aims at something else, leave out `cases` and give the reason: `"skip": "Aims at time lost in long runs."` Rung b is then left out for the whole climb.

   A mark to start from: `min_wins` 2 with 6 missed tasks. If unchanged awl solves a third of them on a new try, a change without effect passes in 18% of climbs, and one that lifts them to two thirds in 64%.

## Start

```bash
HLAB_STAGE=deepswe-sample python3 scripts/ready.py docker harbor model proxy dataset slot   # the stage makes it look for DeepSWE v1.1
python3 scripts/climb.py init loop1 --local --ladder ladder.json --dataset deepswe --awl ~/Dev/awl --base "$(git -C ~/Dev/awl rev-parse origin/main)" --tasks A.txt --second-tasks B.txt --repeats 1
python3 scripts/climb.py loop loop1 --dry-run              # every rung with stand-ins and made-up numbers, no model
python3 scripts/climb.py loop loop1 --steps 1 --hours 10   # one real step
```

The same `loop` command goes on after an interruption: finished answers and trials are kept. Only a whole run during which the lab itself was killed is run once more, because nobody saw the model server at its end. `touch climbs/loop1/STOP` stops it before the next trial or phase; remove the file to go on.

- `climb.py status loop1`: where it is. `climbs/loop1/attempts.jsonl`: every attempt, also the failed ones. `climbs/loop1/state.json` holds the results and, as `shortlist`, the changes with better odds.
- awl's own lint fails once a promise in its `arena/LOG.md` is 14 days old. Then every change ends at rung a, whatever it does. Start from a fresh `main`, and look there first if several steps in a row fail lint.
- `candidates/NNN/gate.log` has the errors of rung a, `candidates/NNN/rN/` what the writer did in each round.
- Exit codes: 1 refused, or the setup failed and `loop` gave up waiting, 3 the slot is busy, 4 a role waits for a file, 5 the climb stopped and says why (`climb.py resume loop1 --reason "..."`).

## A cloud model in a single role

Off by default. `--cloud-role cause` (or `propose`, `write`, `review`; it can be given more than once) together with `--allow-cloud` at `init` hands that role over by file. The loop then stops with exit code 4 and names `candidates/NNN/roles/ROLE/input.json`. Give the cloud model that file and nothing else, save its reply as `output.json` beside it, and start the loop again. The local model gets the same input. The scripts send nothing themselves.
