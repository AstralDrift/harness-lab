"""Harbor's Pi, told what a careful user would put in models.json: the model's real window and its longest reply.

Harbor 0.24.0 writes neither, so Pi 1.2.0 falls back to a window of 128,000 and replies of 16,384 tokens. It then ends the
run when a reply reaches that limit. With both set, Pi asks for as much as the window has left. Its compaction stays as
shipped: it starts 16,384 tokens before the end of the window it was told.

The task text goes in through a file (PROTOCOL.md: a model's `pkill -f` must not end the shell that waits for the agent).
"""
import shlex
import tempfile
from pathlib import Path

from harbor.agents.installed.pi import Pi as HarborPi

TEXT = "/tmp/harbor-instruction"


class Pi(HarborPi):
    def __init__(self, *args, context_window=None, max_tokens=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.limits = {k: int(v) for k, v in (("contextWindow", context_window), ("maxTokens", max_tokens)) if v is not None}
        self.quoted = None

    def _build_custom_models_json(self, access, model_id):
        config = super()._build_custom_models_json(access, model_id)
        for provider in (config or {"providers": {}})["providers"].values():
            for model in provider["models"]:
                model.update(self.limits)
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
        return await super().exec_as_agent(environment, command=command, **kwargs)
