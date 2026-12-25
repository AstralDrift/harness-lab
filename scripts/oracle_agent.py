"""Harbor's oracle, which runs a task's own reference solution, after the preparation that an agent's container gets here (scripts/release_check.py)."""
import os
from pathlib import Path

from harbor.agents.oracle import OracleAgent
from harbor.models.trial.paths import TrialPaths

import board_setup


class Oracle(OracleAgent):
    def __init__(self, logs_dir, task_dir, **more):
        super().__init__(logs_dir, Path(task_dir), TrialPaths(Path(logs_dir).parent), **more)  # Harbor gives these only to its own `oracle`

    async def setup(self, environment):
        await super().setup(environment)
        if (repo := os.environ["HLAB_HISTORY"]) != "keep":
            await environment.exec(command=board_setup.STRIP.replace("@REPO@", repo), user="root")
