"""Pinned Oppi extension on Harbor's Pi adapter."""
from hashlib import sha256
from pathlib import Path

from harbor.agents.installed.pi import Pi


class Oppi(Pi):
    @staticmethod
    def name():
        return "oppi"

    async def install(self, environment):
        source = Path(__file__).resolve().parents[1] / "cache/oppi.ts"
        if sha256(source.read_bytes()).hexdigest() != "7817c51668c6e237c332b252769cc026767c87a8743bf41a835464c14453a1a7":
            raise ValueError("Expected huggingface/oppi extension at 69332e8")
        await super().install(environment)
        await environment.upload_file(source_path=source, target_path="/tmp/oppi.ts")

    def build_cli_flags(self):
        return "--extension /tmp/oppi.ts " + super().build_cli_flags()

    def parse_version(self, stdout):
        return super().parse_version(stdout) + "+oppi.69332e8"
