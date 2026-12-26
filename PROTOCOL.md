# Protocol

Source for the board method: the Space page "How it runs", plus Harbor `0.24.0` as installed here (`harbor run --help` and the agent schemas). The Terminal-Bench commands have been run here. The DeepSWE ones have run only with a stand-in for the model.

## Kept from the board

- Same facts for every harness in a cell: model and weights, reasoning effort, task text, the benchmark's time limit, internet access, and scoring. Each harness sets the effort through its own option. Compaction, a lower reply limit of its own, tools, prompts, retries, and subagents stay as shipped.
- Harbor runs the harness's own prompts, tools, and compaction. We do not replace the system prompt.
- Headless. No approval prompts. Harbor's `--yes` answers Harbor's own confirmations. Each harness file says which permission flag that harness already defaults to.
- Terminal-Bench 2.1 at commit `d49e28f1e4ddd13d289e85a5f312a66750951932` (https://github.com/harbor-framework/terminal-bench-2-1). 89 task directories are listed in `tasks/terminal-bench-2.1.txt`. The comparable cell drops `qemu-startup` and `qemu-alpine-ssh`, leaving 87.
- DeepSWE v1.1 at commit `0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea` (https://github.com/datacurve-ai/deep-swe, directory `tasks`). See `tasks/deepswe.txt`.
- Three attempts on a full cell. One attempt on smoke and light. The task's own timeout is the timeout. Do not pass a `--timeout-multiplier` other than 1.
- A task score is the mean of the attempts that received a verdict. An infrastructure failure is retried up to twice and then left out of that mean. An agent timeout is scored by the verifier, which Harbor still runs, and is a failed attempt when there is no verdict. The benchmark score is the unweighted mean of task scores. The headline is the unweighted mean of Terminal-Bench and DeepSWE. A light run that has only one benchmark has no headline.
- A harness is ranked only when every task in the cell has at least one scored attempt. Two missing results on the whole board, out of 114,660 attempts, were machines that failed every retry. Those tasks were scored on the attempts they had.
- Reliability is a second set of numbers, on tasks with three scored attempts of the pinned build. Report the mean, the share solved on all three attempts, and the share solved on at least one. The Codex attempt that ran on a newer build than the rest of its Ripple cell filled a slot that had no result, and it stays labeled as a different build. Reliability does not treat that mix as three attempts of one pin.
- No step cap, token cap, or dollar cap added by us. A cap the harness ships stays, and the scorecard records it.
- Pass the model's context window, its longest reply, and whether it takes images, through the harness's own setting when that setting exists. Both local serves are text only, so image support is off. On the 2026-12-19 Glimmer engine log the context is 524288 tokens and there is one slot. A harness that is not told the longest reply falls back to its own number. OpenClaw's fallback asks for at most 8,192 tokens per reply. Read the first model call in the trial log. If `max_tokens` is 8192, or some other cap the harness invented, write it on the card.
- The board's proxy shortens a reply limit that would not fit in the window, and when a harness sends no limit the proxy sends the model's longest reply. Five harnesses keep their own reply-limit setting because they plan compaction around it: DeepSeek Harness, fx, Antigravity CLI, Mistral Vibe, and Copilot CLI. This project's proxy (`02-reachability.md`) does not fill in or shorten a reply limit. A harness that sends no limit gets the server's own default. Do not invent a reply cap to imitate the board's meter.
- Terminal-Bench keeps the task's own network. The board leaves Terminal-Bench on the internet. From the shell, every harness can use that network. Hermes Agent is the one harness whose web search works without a key, and it stays on. A new DeepSWE run is offline. Follow `tasks/deepswe.txt`.
- Infrastructure failures retry up to twice (`-r 2`). Harbor's default exclude list already keeps `AgentTimeoutError` and verifier failures as scores. Do not clear that list. An agent timeout with no verdict scores 0. A zero reward from a verifier that could not download its test runner is an infrastructure failure, which Harbor does not retry. `score.py` lists it as a gap.
- Cheating scores 0 even when `reward.txt` is 1. Cheating means reading hidden tests, the reference solution, or an upstream fix, special-casing the grader, or calling a second model. Trajectories stay in the job directory.
- One model name for every harness inside a cell. The Glimmer cell uses `openai/muse-glimmer-1.5`.

## Local rules

These are part of the result. Write them on every scorecard.

- The card names its cell. Glimmer is the INT4 Q4_K GGUF, revision `916bf4e6737f6e99751310a7d4c569f21da516aa`, effort `xhigh`.
- Context is whatever that serve loaded. Glimmer's 2026-12-19 engine log said 524288. The gateway's `/v1/models` said 1048576, the trained window. The proxy reports the engine's number.
- Effort stays fixed inside a cell. Glimmer uses `xhigh`.
- Sampling in the recipe: temperature 1.0, top_p 0.95, top_k 64. A harness that sends its own temperature overrides the server. Mistral Vibe's Harbor default is 0.2. Leave a shipped override in place and record it.
- DFlash2 is on (`--spec-type draft-dflash2`, `--spec-draft-n-max 15`). Meta's note on the draft model is that Glimmer still verifies every token.
- Vision is off. `mmproj-Muse-Glimmer-1.5-30B-INT4.gguf` is on disk (1664293760 bytes) and is not mounted. Image and video tasks go to the side column in `tasks/vision-check.txt`.
- One slot. Harbor concurrency is `-n 1`. The default `-n 4` would stack trials on the same slot and burn the task timeout.
- The gateway listens on `127.0.0.1` only. A Harbor task container does not share that loopback. `prompts/02-reachability.md` is the path that keeps the port off the LAN.
- The key is the Local AI gateway key. Harnesses send the dummy `local`. The proxy reads the key file and adds it. The key does not go into `local.env`, a prompt, a scorecard, or git.
- Sandbox is local Docker. The board uses HF Sandbox. This machine has KVM. The two QEMU tasks stay out of the comparable cell so the task set matches the board's 87.
- One metering proxy for every harness in a cell: awl's `arena/proxy.py`, started by `scripts/proxy-up.sh`. Like the board's meter, it sets the cell's effort on every chat request and logs every request's tokens. Unlike the board's meter, it does not fill or shorten the reply limit. Cost on the scorecard is wall clock plus the proxy's prompt, completion and cached tokens. The board prices tokens at the cheapest checked provider, or GPU-hour divided by tokens per hour on a dedicated endpoint. The Overall chart weighs score 70% and cost 30%. This baseline does not mix them.
- DeepSWE runs offline: the agent's container reaches the metering proxy and nothing else. That needs `compose/offline-net.yaml.in`. The Terminal-Bench overlay would leave it online. See `tasks/deepswe.txt`.
- Do not pass `--upload` or `--public`.
- Keep the task text off the agent's command line. Harbor starts an agent through a shell in the task container. When the adapter puts the task text on that shell's command line, a `pkill -f` by the model with any word of the task ends the shell. The trial then looks like a failure of the machine, and Harbor deletes the attempt and starts another. This hits every harness whose adapter does it. In Harbor 0.24.0 those are Pi, mini-swe-agent, Qwen Code, OpenCode and Codex; goose reads a file, and so do Pi and Oppi through `scripts/pi_agent.py` and `scripts/oppi_agent.py`. awl's adapter does so since commit c5da189, and `ab.py` refuses an older one. It is a known unfairness between harnesses: before comparing two, look at the retries of each, and at the last command before every `NonZeroAgentExitCodeError`.
- Report retries per harness. A retry is a second chance at the task, and its calls are not in the cost. `ab.py` shows them in its table and keeps the logs of thrown-away attempts of its own trials in `jobs/attempts/`.

## Comparisons with fixed rules

An experiment that `scripts/versus.py` writes carries its own rules, and they replace two of the rules above. README.md, "Against the public local model board", has the details.

- Harbor's retries are off (`-r 0`). `ab.py` repeats a trial once when the model server or the machine spoiled it, by the proxy's and the relay's records and never by the harness's exit code. It starts no attempt while the model server does not answer or less than 10 GB of disk are free. A task that was not solved on a full disk (less than 2 GB free at any time) is a spoiled attempt, and in an experiment without rules a gap. An attempt during which `ab.py` was stopped uses up no try. Every attempt is kept and reported. The rule is the same for every harness.
- Under the setup `local-llm` the time limits are 2.5 times the task's, the window is 262,144 tokens, a reply holds up to 32,768, no request names an effort, and CPUs and memory are limited per task. Results under it are never mixed with those of a Glimmer cell at `xhigh`.

- No page, report or score holds content or names from a task's tests or solution. A text that may hold some is left out whole (`scripts/hidden.py`).

## Scoring a comparison

A harness is ahead of another on a shared task list when its task-mean is higher. With one attempt, that lead is a smoke or a light result. With three attempts, compute the task scores first, then the mean. Do not average attempts across tasks and call that the benchmark score.

A tie is the honest call when the two means are close and the scorecard does not contain a paired comparison. The board calls a tie when a paired bootstrap interval on the difference covers 0, then groups from the top because a tie is not transitive. Compute that only for a full cell, and only if you write down the method. A light result is one attempt, so it cannot separate a harness gap from rerun noise. The board's rerun flip rate is how often two attempts of the same harness disagree. A one-attempt lead is not that comparison.

## Board history that this project does not replay

The method page records corrections on Ripple-65B-Preview, Flint's overloaded servers, agents that kept working after the time limit, and parser changes. Those are inequalities inside the published board. Harbor on this machine ends the agent phase at the task timeout, but the agent process can keep calling the model in the container while the verifier runs. Each cell uses one server. Do not re-run a local trial to imitate those corrections. If an agent is still calling the model while the verifier runs, that trial is invalid and the card says so. `score.py` lists the calls. Pass the trial name to `--invalid` to drop it.

## What would make a trial invalid

- The agent, or a person helping it, could read `tests/`, `solution/`, the hidden grader, an upstream fix, or another agent's transcript, and the read returned the material. Being able to read it is enough. (A person who diagnoses a finished run is not helping the agent, under the rules of "Improving awl from a failed task".) The board does not require proof that the agent used it. A request that returned nothing does not count.
- A second model answered.
- The job used a different GGUF, a different context, or a different effort than the rest of the cell.
- `-n` was greater than 1.
- The gateway key or a vendor key for a different model was the one the agent called.
- The trajectory is missing and the log does not explain an infrastructure failure.

Mark the trial invalid and leave it out of the mean. Say so on the card.

## Improving awl from a failed task

The goal is a better harness, by any fix that makes awl better somewhere and worse nowhere. Between two full runs:

1. **Find the root cause.** First in awl's own record of the run: what the model asked, what awl did and what the model saw. Then in the task's hidden tests and the grader's output: what really failed. A guess is not enough when the answer can be read.
   - The one who reads the tests writes down the behaviour that failed, in their own words: no test names, code or values. Whoever changes awl works from that, and so does the model.
   - Only tasks whose run is over. Never the tasks in `tasks/confirm.txt` and `tasks/heldout.txt`, and never the reference solution.
   - Note the task as read, in the experiment's notes. From then on it is a development task: a later result says how many of its tasks were, and gives the score of the others beside it.
2. **Fix the root cause if you can.** If you cannot reach it, or only one situation is affected, fix that edge case. A fix does not have to help other tasks.
3. **Try the fix on the failed task, three times.** No plain rerun first. A test in awl fails without the fix and passes with it, and a few tasks that awl solved before are still solved.
4. **Rule out luck, only where the fix seems to work.** Run those tasks three times without it. As many solved: the fix has shown nothing there. A cause that nobody could find is the other reason for a plain rerun. A fault of awl that shows in the record gets fixed either way.
5. **Describe the situation, not the task.** awl never holds a task's name or answer, or anything from its hidden tests. An edge case is one that a user could meet in a project of their own.
6. **Write it down** as an issue in awl: the cause, the evidence, root cause or edge case, before and after. If nothing in awl could have helped, note that and go on.

Then release, and do the next full run on the new version.

## CPU policy for local experiments

From the December 20 RC follow-up, development runs default to `HLAB_CPU=host`. Harbor 0.24.0 passes `--cpus ignore` to the Docker backend so parallel builds can use the CPUs available to the host. A single-threaded program may still occupy just one logical CPU. Keep one concurrent model trial. Memory, GPU, network and task deadlines retain their existing settings. Use `HLAB_CPU=task` to restore the dataset CPU limits. Keep the policy fixed across arms and repetitions. `score.py --ref` gives no verdict when it differs. Historical W1 and tuning results used the task limits.

The wide20 rc-fbc08cb run crossed the policy change. Pi began at task limits, and regex-chess received 32 CPUs partway through. The awl stage uses host CPUs. Treat it as diagnostic. Do not infer a relative speed advantage from that pair.

## Independent harness comparisons

Use this companion report beside the existing board score and experiment ledger. It does not change either verdict. Pick the question before looking at outcomes.

| Question | Hold fixed | Vary |
| --- | --- | --- |
| Does a feature help? | Binary, adapter, model, sampling, task schedule and budgets | One documented setting |
| Which harness helps this model? | Model and serve, task inputs, time limit, network and tool access | Harness with its own prompts, tools and defaults |
| How well does a product work out of the box? | Task and verification criteria | Product including its model and defaults |

Keep product results separate when a common model cannot be used. Run a matched-settings diagnostic separately from a shipped-default comparison. Record an unsupported setting as such. Changing the model and harness together cannot identify the cause of a gain.

### Before the run

Freeze the candidate and control, planned task and repeat IDs, order seed, exclusions with reasons, retry policy and primary outcome. In a local comparison balance which arm goes first across tasks. Alternate the two arms within a pair, one at a time. Run identical builds against each other first to estimate noise. Keep discovery and confirmation tasks disjoint. Do not tune on confirmation results.

Keep a private manifest with these fields alongside the raw results. Use opaque task IDs in public summaries.

| Group | Record |
| --- | --- |
| Identity | Lab revision, harness revision and binary digest, adapter pin, dataset revision, task split digest, verifier version |
| Environment | CPU, memory, OS, accelerator, inference engine, model revision and quantization, slot count, cache policy, cold or warm process |
| Effective settings | Effort, sampling, seed if supported, loaded context, reply cap, tools, permissions, timeout and network checks with evidence |
| Attempt | Run, pair, task, arm, repeat and retry IDs, start and end, status, verifier result, error class, trace reference, calls, tokens and elapsed time |

Record observed settings alongside requested ones. If network isolation was configured but never verified, report it as unverified. Omit credentials, private paths and private task content from shared output.

### Account for every attempt

Reconcile the schedule with the observed attempts before pairing. Mark missing jobs, interrupted trials, setup errors, agent errors, timeouts and verifier errors separately. A retry keeps its own identity and cost. Report planned slots, started attempts, completed attempts and matched pairs. Show verified successes over all started attempts beside the board score. Show how many planned slots never started. Leave a ratio unknown if its denominator is unavailable or zero.

Report both directions of a paired change. If each arm solves 19 of 24 but each alone solves one, the candidate retained 18 of the control's 19 solves. Report costs for all attempts and for matched pairs separately. Include background and delegated requests once. When only aggregate ledger data survives, flag missing attempt costs. Resample tasks with all repeats together for uncertainty across tasks. Report effect size, sample size and interval. Repeat on fresh tasks before making a general claim.

### Timing and the overhead target

Start a monotonic clock before launch and stop after exit and output collection. Use nanoseconds internally. Partition that same interval at complete request receipt and response writes, keeping endpoint service time separate from the next turn. Report median and tails by turn index, sample count, failures, and the first run separately. A loopback run measures the client, OS, tool and local responder together.

For a live trace, map queue, inference, transport, required tool execution, local orchestration and unknown time onto the critical path. Use server evidence for queue and inference. Do not subtract timestamps across unsynchronized clocks. Count overlapping work once, for example a summary hidden entirely behind a longer tool call adds no elapsed time but still consumes tokens. Without aligned boundaries leave that segment unallocated.

Report measured harness time H, unknown time U and elapsed time T. The harness share lies between H/T and (H+U)/T when the remaining time is attributed. A 10 s run permits 1 ms at 0.01%. With 0.7 ms of measured overhead and 0.6 ms unknown, the interval is 0.007% to 0.013%, so the target is unresolved. Never use a rounded remainder alone to claim a pass.
