"""Probe an executable that actually talks to the local endpoint."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/performance.py"
CLIENT = """
import http.client, json, os, pathlib
assert "PROBE_SECRET" not in os.environ and os.environ["AWL_SANDBOX"] == "on"
assert not list(pathlib.Path.home().iterdir())
conn = http.client.HTTPConnection(os.environ["AWL_URL"].split("//")[1])
messages = []
while True:
    conn.request("POST", "/v1/chat/completions", json.dumps({"messages": messages}))
    reply = conn.getresponse()
    assert reply.status == 200
    data = reply.read()
    assert data.endswith(b"data: [DONE]\\n\\n")
    delta = json.loads(data.splitlines()[0][6:])["choices"][0]["delta"]
    if "content" in delta:
        print(delta["content"])
        break
    call = delta["tool_calls"][0]
    assert call["function"]["name"] == "read"
    content = pathlib.Path(json.loads(call["function"]["arguments"])["path"]).read_text()
    messages.append(dict(role="tool", tool_call_id=call["id"], content=content))
"""


class Performance(unittest.TestCase):
    def probe(self, program, *args):
        with tempfile.TemporaryDirectory() as d:
            binary = Path(d, "awl")
            binary.write_text(f"#!{sys.executable}\n" + program)
            binary.chmod(0o700)
            result = subprocess.run([sys.executable, SCRIPT, "--awl", binary, "--repeat", "2", *args],
                                    env=dict(os.environ, PROBE_SECRET="redacted"), text=True,
                                    capture_output=True, timeout=15)
            rows = [json.loads(line) for line in result.stdout.splitlines()]
            self.assertEqual([r["attempt"] for r in rows], [1, 2], result.stderr)
            return result.returncode, rows

    def test_reconcile(self):
        for n in (0, 3):
            code, rows = self.probe(CLIENT, "--reads", str(n))
            self.assertEqual(code, 0)
            for row in rows:
                self.assertEqual(row["requests"], n+1)
                self.assertEqual(len(row["read_turn_ns"]), n)
                spans = [row["first_request_ns"], *row["read_turn_ns"], *row["endpoint_ns"], row["finish_ns"]]
                self.assertGreaterEqual(min(spans), 0)
                self.assertEqual(sum(spans), row["total_ns"])

    def test_false_success_and_wrong_result(self):
        for program in ('print("probe-complete")', CLIENT.replace('content=content', 'content="wrong"')):
            code, rows = self.probe(program)
            self.assertEqual(code, 1)
            self.assertEqual([r["status"] for r in rows], ["invalid"] * 2)

    def test_timeout(self):
        code, rows = self.probe("import time; time.sleep(20)", "--timeout", "1")
        self.assertEqual(code, 1)
        self.assertEqual([r["status"] for r in rows], ["timeout"] * 2)
