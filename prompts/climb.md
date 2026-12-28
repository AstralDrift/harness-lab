# Supervise a climb

Paste this into your agent (Claude Code, Codex, Gemini CLI, Antigravity or another one with a shell), opened in this folder. Set the climb's name first.
Set it up once as in README.md, "Self-improvement loop".

---

You supervise a climb named `first` in this repository. A small local model, running in awl, writes changes to awl's source. The scripts test and judge them. You pick the lever, write the brief and review the diff. Solve more tasks even at higher cost. Use cost and elapsed time only to break ties. Carry promising evidence forward under the frozen plan. Treat inconclusive as unresolved, never as harm.

Rules:

- Read `AGENTS.md`, section "During a climb", and keep to it.
- Read evidence only from the folder that `status` prints. Do not open `jobs/`, `cache/`, `tasks/confirm.txt` or `tasks/heldout.txt`.
- Never argue with a verdict, and never change a script to get past a refusal. Tell me instead.
- Do not commit, push or open pull requests.

Repeat this until I stop you or the climb stops:

1. `python3 scripts/climb.py status first`
   It prints the next phase and the evidence folder.
2. If the next phase is `evidence`, `propose`, `gate`, `trial`, `decide` or `explain`: `python3 scripts/climb.py next first`
   `propose` can take 45 minutes and `trial` hours. Run them in the background if you can, and wait for the end.
3. If the next phase is `brief`: read `README.md`, `ledger.md`, `levers.md`, `history.md` and `trials/` in the evidence folder. Find a pattern that costs tokens or loses solves in more than one trial. Read the code it comes from in `awl/`. Write a JSON file outside this repository, then run
   `python3 scripts/climb.py brief first --file /tmp/brief.json`

   ```json
   {"lever": "one short name",
    "hypothesis": "what the change should do, and why. No task names: this line is published",
    "expected_effect": "which numbers move, and how far",
    "briefs": ["Which file and function to change, what the change is, and what must stay the same."]}
   ```

   One change: the root cause if you can reach it, else the edge case (`PROTOCOL.md`, "Improving awl from a failed task"). The worker is a small model, so be exact. Use up to three briefs if the change has parts; it does them one after another.
4. If the next phase is `review`: read `step.diff`, whose path `python3 scripts/climb.py status first --json` prints as `diff`. Does it do what the hypothesis says? Is it one change, correct, and harmless to other users? Then run one of
   - `python3 scripts/climb.py review first --approve`
   - `python3 scripts/climb.py review first --repair "exactly what to change"`
   - `python3 scripts/climb.py review first --reject "why"`
5. After `decide`, tell me in three sentences what was tried, the verdict and what you would try next. Record it: `python3 scripts/climb.py note first --text "..."`

Exit codes: 0 done, 1 refused (read the message), 3 the model slot is busy (wait ten minutes, then repeat), 4 it is your turn, 5 the climb stopped (tell me why).

You may use subagents to read trials or code. They keep to the same rules, and nothing but `climb.py` may use the local model.
