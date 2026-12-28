"""Harbor's verifier for Terminal-Bench 4.1, which also reads a grade in a folder that the grader closed.

Some of its graders run as root, make /logs/verifier root's and shut it to everyone else. Harbor 0.24.0 looks for the grade there at once,
and gives the folder to the host's user only later, so without root on the host the trial ends with a PermissionError (issue 6). Here the
folder is given over first, but only when the grade could not be looked at. The grader is not run again.
"""
import contextlib
import os

from harbor.models.task.verifier_mode import resolve_verifier_environment_definition
from harbor.models.verifier.result import VerifierResult
from harbor.verifier.verifier import RewardFileNotFoundError
from harbor.verifier.verifier import Verifier as HarborVerifier


class Verifier(HarborVerifier):
    def __init__(self, task, step_name=None, **more):
        # Harbor tells only its own verifier that the grader's image holds the tests. Any other would upload the task's over them.
        step = next((s for s in task.config.steps or () if s.name == step_name), None)
        own = resolve_verifier_environment_definition(task.config, task.paths, step)
        super().__init__(task=task, step_name=step_name, skip_tests_upload=bool(own and own.bundled_tests), **more)

    async def verify(self):
        grades = {self.trial_paths.reward_json_path: self._parse_reward_json, self.trial_paths.reward_text_path: self._parse_reward_text}
        try:
            return await super().verify()
        except PermissionError as e:
            if str(e.filename) not in map(str, grades):
                raise  # not from reading the grade
        except RewardFileNotFoundError:  # Python 3.14's exists() says no when it may not look
            if os.access(self.trial_paths.reward_json_path.parent, os.X_OK):
                raise
        self.logger.info("The grader closed its results folder. It is given to the host's user before the grade is read")
        await self.environment.prepare_logs_for_host()
        for file, read in grades.items():  # in Harbor's order
            with contextlib.suppress(FileNotFoundError):
                file.stat()  # raises when the folder is still closed
                return VerifierResult(rewards=read())
        raise RewardFileNotFoundError(f"No reward file found at {' or '.join(map(str, grades))}")
