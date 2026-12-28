"""Harbor's Pi, told what a careful user would put in models.json: the model's real window and its longest reply.

Harbor 0.24.0 writes neither, so Pi 1.2.0 falls back to a window of 128,000 and replies of 16,384 tokens. It then ends the
run when a reply reaches that limit. With both set, Pi asks for as much as the window has left. Its compaction stays as
shipped: it starts 16,384 tokens before the end of the window it was told.

The task text goes in through a file (PROTOCOL.md: a model's `pkill -f` must not end the shell that waits for the agent).
"""
import json
import shlex
import tempfile
from pathlib import Path

from harbor.agents.installed.pi import Pi as HarborPi
from harbor.agents.installed.pi import PiOptions

import board_setup
import web_filter

TEXT = "/tmp/harbor-instruction"


class Options(PiOptions):
    context_window: int | None = None
    max_tokens: int | None = None


class Pi(HarborPi):
    options_model = Options
    quoted = command = None

    def _build_custom_models_json(self, access, model_id):
        config = super()._build_custom_models_json(access, model_id)
        limits = {"contextWindow": self.options.context_window, "maxTokens": self.options.max_tokens}
        for provider in (config or {"providers": {}})["providers"].values():
            for model in provider["models"]:
                model.update({k: v for k, v in limits.items() if v is not None})
        return config

    async def run(self, instruction, environment, context):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "instruction"
            file.write_bytes(instruction.encode())
            file.chmod(0o644)  # the agent user reads it
            await environment.upload_file(file, TEXT)
        self.quoted = shlex.quote(instruction)
        try:
            await super().run(instruction, environment, context)
        finally:
            self.quoted = None

    async def exec_as_agent(self, environment, command, **kwargs):
        if self.quoted and "pi --print" in command:
            if command.count(self.quoted + " 2>&1") != 1:
                raise ValueError("Harbor's pi command has changed; review scripts/pi_agent.py")
            # x: $() drops newlines at the end.
            command = f"p=$(cat {TEXT} && printf x) || exit 1; " + command.replace(self.quoted + " 2>&1", '"${p%x}" 2>&1')
            self.command = command, kwargs
        return await super().exec_as_agent(environment, command=command, **kwargs)


class BoardPi(board_setup.NoHistory, Pi):
    """Pi as the public local model board sets it up (board_setup.py): no effort in the request, the system prompt in the
    system role, no `store`, and up to three nudges when a run ends on an empty reply. Its compaction stays as shipped."""
    NUDGES = 3
    NUDGE = "Your last reply was empty. If the task is not finished and checked, go on with the tools. If it is, say in a few words what you changed."
    ENV = {"PI_OFFLINE": "1", "PI_SKIP_VERSION_CHECK": "1", "PI_TELEMETRY": "0"}

    def _build_custom_models_json(self, access, model_id):
        config = super()._build_custom_models_json(access, model_id)
        for provider in config["providers"].values():
            provider["compat"] = {"supportsDeveloperRole": False, "supportsStore": False, "supportsReasoningEffort": False}
            for model in provider["models"]:
                model.update(reasoning=True, input=["text"])
        return config

    @web_filter.filtered
    async def run(self, instruction, environment, context):
        await super().run(instruction, environment, context)
        for _ in range(self.NUDGES):
            if not await self.ended_empty(environment):
                return
            command, kwargs = self.command
            command = command.partition("|| exit 1; ")[2].replace(' "${p%x}" 2>&1', f" --continue {shlex.quote(self.NUDGE)} 2>&1").replace("tee /", "tee -a /")
            await self.exec_as_agent(environment, command=command, **kwargs)

    async def exec_as_agent(self, environment, command, **kwargs):
        if "pi --print" in command:
            kwargs["env"] = {**(kwargs.get("env") or {}), **self.ENV}
        return await super().exec_as_agent(environment, command=command, **kwargs)

    async def ended_empty(self, environment):
        """Whether the last reply has neither text nor a tool call. One that failed or was stopped is not empty."""
        out = await environment.exec(command=f"tail -n 200 {shlex.quote(str(self.environment_logs_dir / self._OUTPUT_FILENAME))}")
        last = None
        for line in (out.stdout or "").splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict) and event.get("type") == "message_end" and (event.get("message") or {}).get("role") == "assistant":
                last = event["message"]
        if last is None or last.get("stopReason") in ("error", "aborted"):
            return False
        return not any(p.get("type") == "toolCall" or p.get("type") == "text" and p.get("text", "").strip() for p in last.get("content") or [])
