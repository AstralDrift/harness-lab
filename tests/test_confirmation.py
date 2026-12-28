"""Exercise the frozen confirmation command without a runner or real lists."""
import tempfile
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import climb


class Confirmation(TestCase):
    def test_next_look_and_final_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            arm = dict(binary="toy", sha256="a"*64)
            c = SimpleNamespace(dir=Path(tmp), verify=mock.Mock(), save=mock.Mock(),
                                conf=dict(name="toy", policy=dict(looks=2)),
                                s=dict(ref=arm, control=arm, confirms=0, accepted=[1]))
            def judge(c, path, *args):
                return dict(name=path.stem, verdict="promising" if path.stem.endswith("1") else "inconclusive",
                            reason="test", look=1 if path.stem.endswith("1") else 2)
            with mock.patch.multiple(climb, read_list=lambda p: ["toy"], judge=judge, change=lambda line: "",
                                     experiment=mock.Mock(), verify_look=mock.Mock(), run_ab=mock.DEFAULT) as mocks:
                self.assertIn("promising", climb.confirm(c))
                self.assertIn("inconclusive", climb.confirm(c))
                self.assertIn("inconclusive", climb.confirm(c))
                self.assertEqual([call.args[1].stem for call in mocks["run_ab"].call_args_list],
                                 ["climb-toy-confirm1", "climb-toy-confirm1-r2"])
