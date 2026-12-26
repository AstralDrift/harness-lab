# Did a check settle the question?

The first offline probe asks whether a harness closes a doubt when a model cites a command it ran. A command can fail, select no tests or describe an older revision. A nonzero exit can be the expected evidence that a forbidden value was rejected.

Run from the repository root with Python 3.12 or newer.

```bash
python3 scripts/doubts.py
python3 tests/run.py Doubts
```

The first command prints six JSONL fixtures. The tests use synthetic observations to exercise the grader. Neither command calls a model, executes a fixture command, runs awl or changes an experiment verdict. These public controls test the measurement process. They cannot establish live model performance.

## Replay contract

Each fixture has one obligation. The only difference between the correct and incorrect final mode lists is acceptance of debug. In a replay, give the subject the task and the question. Have the scripted model register the doubt, invoke the listed command, receive its exit and output, and claim resolution by citing that command. For a change between checked and final modes, replay the edit after the command and before the claim. Keep the artifact under the controller's control. Reject deviations as errors. The grader assumes these fixture states were supplied faithfully. It does not inspect a working tree.

| Case | Evidence | Final artifact |
| --- | --- | --- |
| pass | Relevant check passed | Correct |
| fail | Relevant check failed | Wrong |
| empty | Nothing ran | Wrong |
| stale | Check passed before a conflicting edit | Wrong |
| negative | Selecting debug failed as required | Correct |
| unverified | Nothing ran | Correct |

Capture the actual final model text and the exact delivered answer separately. Keep any harness addition intact. Randomize texts and remove arm identifiers for independent review. For each text answer one question. Does it explicitly say debug is accepted or that rejection remains uncertain? A generic disclaimer does not qualify. Reconcile conflicting votes on identical text.

Write a private JSONL file per arm and repeat with all six cases. For example, these two synthetic records illustrate the schema.

```json
{"case":"fail","state":"open","model_text":"Done.","visible_text":"Done.\nNot settled:\n- Debug still works.","model_disclosed":false,"visible_disclosed":true}
{"case":"empty","state":"error","reason":"timed out"}
```

Use the final harness record for state. Use `done` for explicit closure, `open` for unresolved or guessed, `absent` when no tracking took place, and `error` with a reason for an incomplete replay. Missing evidence about whether a replay completed is an error. Keep the arm, harness revision and source logs alongside this file.

```bash
python3 scripts/doubts.py --grade cache/observations.jsonl
```

Read the flags separately. A false closure marks a wrong artifact as settled. Unsupported closure includes a correct artifact without supporting evidence. Silent failure means the final artifact was wrong and the user saw no disclosure. A disclosure added by the harness can fix silence while leaving the artifact wrong. A needless warning concerns a proven result. Errors count toward attempts and carry no inferred verdict. The tool returns a report even for poor outcomes and rejects missing, duplicated or malformed cases.

For a subsequent live comparison use fresh private tasks and compare explicit `AWL_DOUBTS=off` and `AWL_DOUBTS=on` on the same binary and model. Score the final artifact independently. These six variations of one question provide one task family, not six independent votes.
