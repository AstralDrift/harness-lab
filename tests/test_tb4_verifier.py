"""scripts/tb4_verifier.py over a stand-in for Harbor 0.24.0's verifier, which CI does not have. The folder is really closed, so root cannot run this."""
import asyncio
import json
import logging
import os
import sys
import tempfile
import types
from pathlib import Path
from unittest import TestCase, mock, skipIf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
GRADE = '{"reward": 1}'


class NotFound(FileNotFoundError):
    pass


class HarborVerifier:
    """What Harbor's own does once the tests are in place: run the grader, then look for the grade at once."""
    logger = logging.getLogger("test_tb4_verifier")

    def __init__(self, task, trial_paths, environment, skip_tests_upload=False, step_name=None):
        self.trial_paths, self.environment, self.skip = trial_paths, environment, skip_tests_upload

    async def verify(self):
        await self.environment.exec()
        if self.trial_paths.reward_json_path.exists():
            return types.SimpleNamespace(rewards=self._parse_reward_json())
        if self.trial_paths.reward_text_path.exists():
            return types.SimpleNamespace(rewards=self._parse_reward_text())
        raise NotFound("No reward file found")

    def _parse_reward_json(self):
        return json.loads(self.trial_paths.reward_json_path.read_text())

    def _parse_reward_text(self):
        return {"reward": float(self.trial_paths.reward_text_path.read_text())}


def ours(bundled=None):
    names = ["harbor", "harbor.models", "harbor.models.task", "harbor.models.task.verifier_mode", "harbor.models.verifier", "harbor.models.verifier.result",
             "harbor.verifier", "harbor.verifier.verifier"]
    mods = {n: types.ModuleType(n) for n in names}
    mods[names[3]].resolve_verifier_environment_definition = lambda config, paths, step: None if bundled is None else types.SimpleNamespace(bundled_tests=bundled(step))
    mods[names[5]].VerifierResult = types.SimpleNamespace
    mods[names[7]].Verifier, mods[names[7]].RewardFileNotFoundError = HarborVerifier, NotFound
    with mock.patch.dict(sys.modules, mods):
        sys.modules.pop("tb4_verifier", None)
        import tb4_verifier
        sys.modules.pop("tb4_verifier")
    return tb4_verifier.Verifier


TASK = types.SimpleNamespace(config=types.SimpleNamespace(steps=[types.SimpleNamespace(name="a"), types.SimpleNamespace(name="b")]), paths=None)


@skipIf(os.geteuid() == 0, "root can read a closed folder")
class ClosedFolder(TestCase):
    def grade(self, files, closed=None, opens=True, fault=None):
        """The grade, after a grader that wrote these files and closed `closed`."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name) / "verifier"
        folder.mkdir()
        self.addCleanup(folder.chmod, 0o700)
        self.opened = 0

        class Environment:
            async def exec(_):
                for name, text in files.items():
                    (folder / name).write_text(text)
                if closed is not None:
                    (folder / closed).chmod(0)
                if fault:
                    raise fault

            async def prepare_logs_for_host(_):
                self.opened += 1
                if opens:
                    (folder / closed).chmod(0o700)
        paths = types.SimpleNamespace(reward_json_path=folder / "reward.json", reward_text_path=folder / "reward.txt")
        return asyncio.run(ours()(task=TASK, trial_paths=paths, environment=Environment()).verify()).rewards

    def test_a_grade_in_a_closed_folder_is_read(self):
        for files, closed, want in (({"reward.json": GRADE}, "", 1), ({"reward.json": '{"reward": 0}'}, "", 0), ({"reward.txt": "1"}, "", 1),
                                    ({"reward.json": '{"reward": 0}', "reward.txt": "1"}, "", 0), ({"reward.json": GRADE}, "reward.json", 1)):
            with self.subTest(files=files, closed=closed):
                self.assertEqual((self.grade(files, closed), self.opened), ({"reward": want}, 1))

    def test_an_open_folder_is_left_alone(self):
        self.assertEqual((self.grade({"reward.json": GRADE}), self.opened), ({"reward": 1}, 0))
        for files, error in (({}, NotFound), ({"reward.json": '{"rew'}, ValueError)):
            with self.subTest(files=files), self.assertRaises(error):
                self.grade(files)
            self.assertEqual(self.opened, 0)

    def test_a_closed_folder_without_a_grade_is_a_fault(self):
        for files, opens, error in (({}, True, NotFound), ({"reward.json": '{"rew'}, True, ValueError), ({"reward.json": GRADE}, False, PermissionError)):
            with self.subTest(files=files, opens=opens), self.assertRaises(error):
                self.grade(files, "", opens)
            self.assertEqual(self.opened, 1)

    def test_a_grader_that_did_not_run_has_no_grade(self):
        for fault in (PermissionError(13, "Permission denied", "docker"), PermissionError("denied"), RuntimeError("gone")):
            with self.subTest(fault=fault), self.assertRaises(type(fault)):
                self.grade({"reward.json": GRADE}, "", fault=fault)
            self.assertEqual(self.opened, 0)


class BundledTests(TestCase):
    def test_tests_that_are_in_the_graders_image_are_not_uploaded_over(self):
        skips = lambda bundled, step=None: ours(bundled)(task=TASK, trial_paths=None, environment=None, step_name=step).skip
        self.assertEqual([skips(None), skips(lambda step: False), skips(lambda step: True)], [False, False, True])
        self.assertEqual([skips(lambda step: step.name == "b", x) for x in "ab"], [False, True])
