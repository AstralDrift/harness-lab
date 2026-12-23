"""The relay that keeps requests and replies, and what is read from them."""
import contextlib
import http.client
import io
import json
import socket
import struct
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ab
import record
import records
from fake_trials import call
from test_versus import Against


def events(*deltas, finish="stop"):
    out = [{"choices": [{"delta": d, "finish_reason": None}]} for d in deltas]
    out += [{"choices": [{"delta": {}, "finish_reason": finish}]}, {"choices": [], "usage": {"prompt_tokens": 7}}]
    return b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in out) + b"data: [DONE]\n\n"


class Proxy(BaseHTTPRequestHandler):
    """Stands in for the metering proxy."""
    protocol_version = "HTTP/1.1"
    seen, broken = [], threading.Event()

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.seen.append((self.path, body, self.headers.get("Authorization")))
        if b"refuse" in body:
            self.send_response(400)
            self.send_header("Content-Length", "2")
            self.end_headers()
            return self.wfile.write(b"no")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            if b"forever" in body:
                while True:
                    self.wfile.write(b"data: {}\n\n")
                    time.sleep(0.01)
            self.wfile.write(events({"reasoning_content": "hm"}, {"content": "a"}, {"content": "b\u00e9"}, {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "bash", "arguments": "{\"co"}}]},
                                    {"tool_calls": [{"index": 0, "function": {"arguments": "mmand\": 1}"}}]}, finish="tool_calls"))
        except OSError:
            self.broken.set()


class Relay(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        record.LAST.clear()
        Proxy.seen.clear()
        up = ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
        relay = record.server(f"http://127.0.0.1:{up.server_port}", self.out, 0, "127.0.0.1")
        for s in (up, relay):
            threading.Thread(target=s.serve_forever, args=(0.01,), daemon=True).start()
            self.addCleanup(s.server_close)
            self.addCleanup(s.shutdown)
        self.port = relay.server_port

    def post(self, body, path="/run/j1/v1/chat/completions"):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        c.request("POST", path, body, {"Authorization": "Bearer secret"})
        return c.getresponse()

    def kept(self, n):
        for _ in range(500):
            if (self.out / "j1.jsonl").exists() and len(got := record.calls(self.out / "j1.jsonl")) == n:
                return got
            time.sleep(0.01)
        self.fail("not kept")

    def test_the_bytes_pass_and_the_whole_conversation_comes_back(self):
        say = lambda *texts, **more: json.dumps({"messages": [{"role": "user", "content": t} for t in texts], "tools": [1], **more}, indent=1).encode()
        bodies = [say("one"), say("one", "two"), say("summary", "three", reasoning_effort="x")]
        for b in bodies:
            self.assertEqual(self.post(b).read(), events({"reasoning_content": "hm"}, {"content": "a"}, {"content": "b\u00e9"}, {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "bash", "arguments": "{\"co"}}]},
                                                         {"tool_calls": [{"index": 0, "function": {"arguments": "mmand\": 1}"}}]}, finish="tool_calls"))
        self.assertEqual([b for _, b, _ in Proxy.seen], bodies)
        self.assertEqual(Proxy.seen[0][2], "Bearer secret")
        got = self.kept(3)
        for c, b in zip(got, bodies):
            self.assertEqual({"messages": c["messages"], **c["request"]}, json.loads(b))
        self.assertEqual([(c["same"], len(c["new"])) for c in got], [(0, 1), (1, 1), (0, 2)])
        self.assertEqual(got[0]["reply"], dict(content="ab\u00e9", reasoning="hm", finish="tool_calls", usage={"prompt_tokens": 7},
                                               tool_calls=[dict(id="c1", name="bash", arguments='{"command": 1}')]))
        self.assertLessEqual(got[0]["first_s"], got[0]["end_s"])
        self.assertNotIn("secret", (self.out / "j1.jsonl").read_text())

    def test_a_refusal_and_a_hang_up_are_passed_on(self):
        r = self.post(b'{"messages": ["refuse"]}')
        self.assertEqual((r.status, r.read()), (400, b"no"))
        r = self.post(b'{"messages": ["forever"]}')
        r.read(5)
        r.close()
        got = self.kept(2)
        self.assertEqual([(c["status"], c["cut"]) for c in got], [(400, False), (200, True)])
        self.assertEqual(got[0]["reply"], {"raw": "no"})

    def lost(self, how):
        """The relay's record when the server ends its reply in this way, and whether the runner calls it broken."""
        record.LAST.clear()
        (self.out / "j1.jsonl").unlink(missing_ok=True)
        with socket.create_server(("127.0.0.1", 0)) as up:
            def serve():
                c, _ = up.accept()
                with c:
                    got = b""
                    while b"messages" not in got:
                        got += c.recv(65536)
                    head, body = b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n", events({"content": "half"}, finish=None).partition(b"data: [DONE]")[0]
                    c.sendall(head + {"chunk": b"Transfer-Encoding: chunked\r\n\r\n%x\r\n" % (len(body) + 9), "length": b"Content-Length: 9999\r\n\r\n"}.get(how, b"Connection: close\r\n\r\n") + body)
                    if how == "whole":
                        c.sendall(b"data: [DONE]\n\n")
                    if how == "error":
                        c.sendall(b'data: {"error": {"message": "slot lost"}}\n\ndata: [DONE]\n\n')
                    if how == "reset":
                        time.sleep(0.2)  # the relay has read what came
                        c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            t = threading.Thread(target=serve, daemon=True)
            t.start()
            relay = record.server(f"http://127.0.0.1:{up.getsockname()[1]}", self.out, 0, "127.0.0.1")
            threading.Thread(target=relay.serve_forever, args=(0.01,), daemon=True).start()
            c = http.client.HTTPConnection("127.0.0.1", relay.server_port, timeout=10)
            with contextlib.suppress(http.client.HTTPException, OSError):
                c.request("POST", "/run/j1/v1/chat/completions", b'{"messages": []}')
                c.getresponse().read()
            c.close()
            got = self.kept(1)[0]
            t.join()
            relay.shutdown()
            relay.server_close()
        jobs = self.out / "jobs"
        (jobs / "bodies").mkdir(parents=True, exist_ok=True)
        (jobs / "bodies/j1.jsonl").write_text((self.out / "j1.jsonl").read_text())
        return got, ab.relayed(jobs, "j1")[0][2]

    def test_a_reply_that_the_server_cut_off_is_broken_however_the_connection_ended(self):
        for how in ("chunk", "length", "reset", "closed", "error"):
            with self.subTest(how):
                got, broken = self.lost(how)
                self.assertEqual((got["status"], got["cut"], broken), (200, True, True))
        got, broken = self.lost("whole")
        self.assertEqual((got["cut"], got["error"], broken), (False, None, False))

    def test_a_client_that_hangs_up_breaks_nothing(self):
        r = self.post(b'{"messages": ["forever"]}')
        r.read(5)
        r.close()
        self.assertEqual((self.kept(1)[0]["cut"], self.kept(1)[0]["by"]), (True, "client"))
        (self.out / "jobs/bodies").mkdir(parents=True)
        (self.out / "jobs/bodies/j1.jsonl").write_text((self.out / "j1.jsonl").read_text())
        self.assertFalse(ab.relayed(self.out / "jobs", "j1")[0][2])

    def test_a_lone_path_and_the_sign_of_life(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        c.request("GET", "/recording")
        self.assertEqual(json.load(c.getresponse()), {"recording": True})


class Pages(Against):
    def setUp(self):
        super().setUp()
        self.outcomes(_501="fail")
        self.assertEqual(self.ab("run")[0], 0)
        (self.lab / "jobs/bodies").mkdir()
        for job in ("500-awl", "501-pi", "502-pi", "503-awl"):
            trial = next((self.lab / "jobs" / f"awl-verify-{job}").glob("*__*"))
            for f in ("lock.json", "trial.log", "verifier/reward.txt", "verifier/test-stdout.txt", "agent/awl.log" if "awl" in job else "agent/pi.txt",
                      "agent/state/awl/sessions/s.jsonl" if "awl" in job else "agent/pi/sessions/s.jsonl"):
                (trial / f).parent.mkdir(parents=True, exist_ok=True)
                (trial / f).write_text("GRADER SAYS" if "stdout" in f else "x")
            first, then = {"role": "user", "content": "do  it"}, {"role": "tool", "tool_call_id": "c", "content": "boom\n\nCommand exited with code 2"}
            tool = [dict(id="c", name="bash", arguments='{"command": "make ```"}')]
            lines = [dict(t0=11, same=0, messages=[first], request={"tools": [1]}, reply=dict(content="", reasoning="plan", tool_calls=tool, finish="tool_calls")),
                     dict(t0=15, same=1, messages=[then], request={"tools": "same"}, reply=dict(content="All done.", reasoning="", tool_calls=[], finish="stop"))]
            (self.lab / f"jobs/bodies/awl-verify-{job}.jsonl").write_text("".join(json.dumps(dict(x, path="p", status=200, first_s=0.1, end_s=1.5, cut=False, error=None)) + "\n" for x in lines))
            (self.lab / f"jobs/proxy/awl-verify-{job}.jsonl").write_text("".join(json.dumps(call(t)) + "\n" for t in (11, 15)))
        for t in "xy":
            (self.lab / f"cache/terminal-bench-2-1/tasks/{t}/instruction.md").write_text("do\nit\n")
            (self.lab / f"cache/terminal-bench-2-1/tasks/{t}/tests").mkdir()
            (self.lab / f"cache/terminal-bench-2-1/tasks/{t}/tests/test_outputs.py").write_text("def test_made_up():\n    assert answer == 'forty-two sheep'\n")

    def records(self, command):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            return records.main([command, str(self.lab / "exp.json"), "--lab", str(self.lab)]), out.getvalue() + err.getvalue()

    def test_which_pairs_get_a_page(self):
        row = lambda arm, passed, out: dict(arm=arm, passed=passed, prompt=0, cached=0, tokens=out)
        why = lambda a, b: records.telling((row("awl", *a), row("pi", *b)), (1, 0, 1))
        self.assertEqual(why((0, 5), (1, 5)), "pi solved it, awl did not")
        self.assertEqual(why((0, 5), (0, 5)), "neither solved it")
        self.assertEqual(why((1, 5000), (1, 2000)), "both solved it, awl at 2.5 times the cost of pi")
        self.assertIsNone(why((1, 3000), (1, 2000)))

    def test_the_harness_own_output_is_missed(self):
        next((self.lab / "jobs/awl-verify-501-pi").glob("*__*/agent/pi.txt")).unlink()
        self.assertIn("awl-verify-501-pi: no agent/pi.txt", self.records("check")[1])

    def test_complete_and_then_not(self):
        code, text = self.records("check")
        self.assertEqual(code, 0, text)
        self.assertIn("4 finished trials, 0 with something missing", text)
        noted = json.loads((self.lab / "jobs/pages/t/records.json").read_text())["sha256"]
        self.assertIn("jobs/bodies/awl-verify-501-pi.jsonl", noted)
        next((self.lab / "jobs/awl-verify-501-pi").glob("*__*/agent/pi/sessions/s.jsonl")).unlink()
        body = self.lab / "jobs/bodies/awl-verify-502-pi.jsonl"
        body.write_text(body.read_text().splitlines()[0].replace("do  it", "else") + "\n")
        (self.lab / "jobs/bodies/awl-verify-503-awl.jsonl").unlink()
        code, text = self.records("check")
        self.assertEqual(code, 1)
        for part in ("awl-verify-501-pi: no session", "awl-verify-502-pi: 1 requests kept, 2 in the proxy log; the task's text is in no request",
                     "awl-verify-503-awl: no requests and replies", "3 with something missing"):
            self.assertIn(part, text)

    def test_the_table_and_a_page_for_the_task_only_one_solved(self):
        code, text = self.records("pages")
        self.assertEqual(code, 0, text)
        table = (self.lab / "jobs/pages/t/trials.md").read_text()
        self.assertIn("| x | 1 | pi | no | said it was done | 2 | 1 | 1 | 2000 | 60 |", table)
        self.assertIn("2 s at 0:02 bash", table)
        pages = sorted(p.name for p in (self.lab / "jobs/pages/t").glob("*-round*"))
        self.assertEqual(pages, ["x-round1-awl-pi.md"])
        page = (self.lab / "jobs/pages/t/x-round1-awl-pi.md").read_text()
        self.assertIn("# x, round 1: awl solved it, pi did not", page)
        for part in ("### 0:01, call 1 of 2: first call; first failed command", "plan", "````text\n{\"command\": \"make ```\"}\n````", "exited with code 2", "All done."):
            self.assertIn(part, page)
        self.assertNotIn("GRADER SAYS", page + table)
        self.assertNotIn("test_b", page)
