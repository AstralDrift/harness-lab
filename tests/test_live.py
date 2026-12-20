import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import live

STAMP = "2026-12-20T14:16:50Z"


def events(*rows):
    return [(kind, name) for _, kind, name in live.activity([json.dumps(r) for r in rows] + ['{"incomplete"'])]


class Live(TestCase):
    def test_pi_hides_thinking_commands_arguments_and_outputs(self):
        msg = {"type": "message", "timestamp": STAMP}
        rows = events(
            dict(msg, message={"role": "assistant", "content": [
                {"type": "thinking", "thinking": "private"},
                {"type": "toolCall", "name": "bash", "arguments": {
                    "command": "timeout 30 python3 script.py --key SECRET | grep password\nrm malicious"}},
                {"type": "toolCall", "name": "write", "arguments": {"path": "private\x1b.py"}},
            ]}),
            dict(msg, message={"role": "toolResult", "toolName": "bash", "isError": True,
                               "content": [{"type": "text", "text": "secret"}]}))
        self.assertEqual(rows, [("call", "bash   python3 / grep"), ("call", "write   .py file"), ("error", "bash")])

    def test_awl_calls_and_status_without_messages(self):
        rows = events(
            {"awl": "request", "t": STAMP, "ms": 1},
            {"role": "assistant", "content": "private", "reasoning_content": "private",
             "tool_calls": [{"function": {"name": "bash", "arguments": '{"command":"git status"}'}}]},
            {"awl": "tool", "t": STAMP, "tool": "bash", "status": "ok"},
            {"awl": "tool", "t": STAMP, "tool": "other\x1b[2J", "status": "failed"},
            {"awl": "end", "t": STAMP})
        self.assertEqual(rows, [("call", "bash   git"), ("ok", "bash"), ("check", "tool"),
                                ("end", "agent session ended")])

    @patch.object(live, "query", return_value="PID ELAPSED TIME %CPU COMMAND\n1 00:30 00:15 50.0 SECRET")
    def test_process_allowlist(self, query):
        self.assertNotIn("SECRET", live.cpu_line(Path("test__aB12")))
        self.assertEqual(query.call_args.args[2], "test__ab12__env-main-1")
        self.assertEqual(live.cpu_line(Path("-flag")), "")
        query.assert_called_once()

    def test_running_trial_and_completed_trial(self):
        with TemporaryDirectory() as temp, patch.object(live, "ROOT", Path(temp)), \
                patch.object(live, "query", side_effect=lambda arg, *_: "active" if arg == "systemctl" else ""):
            out = Path(temp) / "scorecard/filled/wide10-tag"
            out.mkdir(parents=True)
            (out / "agents.txt").write_text("awl\n")
            (out / "tasks.txt").write_text("fixture\n")
            (out / "status").write_text("now starting awl\n")
            trial = Path(temp) / "jobs/wide10-glimmer-awl-tag/fixture__123"
            sessions = trial / "agent/state/awl/sessions"
            sessions.mkdir(parents=True)
            (sessions / "agent.jsonl").write_text(json.dumps({"awl": "tool", "t": STAMP, "tool": "edit", "status": "ok"}))
            (trial / "config.json").write_text("{}")
            snap = "\n".join(live.snapshot("tag", "wide10"))
            self.assertIn("RUNNING   awl / fixture", snap)
            self.assertIn("edit", snap)
            (trial / "result.json").write_text(json.dumps({"task_name": "fixture"}))
            snap = "\n".join(live.snapshot("tag", "wide10"))
            self.assertNotIn("RUNNING", snap)
            self.assertIn("1/1 finished", snap)
            self.assertIn("fixture   gap", snap)
