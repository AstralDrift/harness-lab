# fx

Board pin 0.0.16. Harbor agent `fx`. Not on the host PATH on 2026-12-19.

Follow `prompts/run.md`. Add:

```bash
-a fx \
--effort xhigh \
--ak version=0.0.16
```

Harbor prefixes the version with `v` when it is missing, so the installer sees `v0.0.16`.

Leave `permission_mode` unset. The Harbor default is `yolo`, which is the headless setting.

Do not set `max_agent_steps`. Do not set a reply limit. fx sends none, and the board's proxy then passes the model's longest reply. This project's proxy does not fill in a reply limit, so an unset limit stays the server's default (llama.cpp: until the window is full). Write that on the card.

fx ends an attempt when the model repeats a tool call fx refused on the previous step, or sends unreadable tool arguments three steps in a row. On Flint that rule ended 373 of 594 attempts. Leave the rule. If a trial ends that way, the reward is whatever the verifier says, and the scorecard quotes the stop reason from the trajectory.
