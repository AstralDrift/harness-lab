#!/usr/bin/env python3
"""Measure AWL's process and read-tool loop against a scripted loopback endpoint."""
import argparse
import hashlib
import json
import os
import platform
import signal
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from time import monotonic_ns

MARK = "probe-read-ok"
DONE = "probe-complete"


def reply(i, reads):
    delta = {"content": DONE}
    if i < reads:
        delta = {"tool_calls": [{"index": 0, "id": f"r{i}", "type": "function",
                                 "function": {"name": "read", "arguments": '{"path":"fixture.txt"}'}}]}
    chunks = [(delta, None), ({}, "tool_calls" if i < reads else "stop")]
    return b"".join(b"data: " + json.dumps({"choices": [{"index": 0, "delta": d,
                    "finish_reason": finish}]}).encode() + b"\n\n" for d, finish in chunks) + b"data: [DONE]\n\n"


class Endpoint(BaseHTTPRequestHandler):
    disable_nagle_algorithm = True
    protocol_version = "HTTP/1.1"
    timeout = 5

    def log_message(self, *args):
        pass

    def do_POST(self):
        s = self.server
        i = len(s.arrivals)
        try:
            length = int(self.headers["Content-Length"])
            if self.path != "/v1/chat/completions" or not 0 < length <= 8 << 20 or i >= len(s.responses):
                raise ValueError
            data = self.rfile.read(length)
            s.arrivals.append(monotonic_ns())
            messages = json.loads(data)["messages"]
            if i and not any(m.get("role") == "tool" and m.get("tool_call_id") == f"r{i-1}"
                             and MARK in m["content"] for m in messages):
                raise ValueError
        except (ValueError, TypeError, AttributeError, KeyError):
            s.invalid = True
            self.send_error(400)
            return
        body = s.responses[i]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        s.sent.append(monotonic_ns())


def trial(binary, reads, timeout):
    with tempfile.TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), Endpoint) as s:
        home, work = Path(tmp, "home"), Path(tmp, "work")
        home.mkdir()
        work.mkdir()
        (work / "fixture.txt").write_text(MARK + "\n")
        s.arrivals, s.sent, s.invalid = [], [], False
        s.responses = [reply(i, reads) for i in range(reads + 1)]
        env = dict(HOME=str(home), PATH=os.defpath, TMPDIR=tmp, AWL_SANDBOX="on",
                   AWL_KEY="probe", AWL_MODEL="probe", AWL_URL=f"http://127.0.0.1:{s.server_port}")
        thread = threading.Thread(target=s.serve_forever, args=(0.02,))
        thread.start()
        try:
            start = monotonic_ns()
            with subprocess.Popen([binary, "-p", "Read fixture.txt."], cwd=work, env=env,
                                  start_new_session=True, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
                try:
                    out, _ = proc.communicate(timeout=timeout)
                    end = monotonic_ns()
                except BaseException:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    raise
        finally:
            s.shutdown()
            thread.join()
        row = dict(exit_code=proc.returncode, requests=len(s.arrivals), total_ns=end-start)
        if s.invalid or proc.returncode or out.strip() != DONE.encode() or len(s.sent) != reads + 1:
            return dict(row, status="invalid")
        return dict(row, status="ok", first_request_ns=s.arrivals[0]-start,
                    read_turn_ns=[a-b for a, b in zip(s.arrivals[1:], s.sent)],
                    endpoint_ns=[b-a for a, b in zip(s.arrivals, s.sent)], finish_ns=end-s.sent[-1])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--awl", required=True, type=Path)
    p.add_argument("--reads", type=int, default=5)
    p.add_argument("--repeat", type=int, default=3)
    p.add_argument("--timeout", type=int, default=30, help="seconds per process")
    args = p.parse_args()
    if not 0 <= args.reads <= 20 or min(args.repeat, args.timeout) < 1:
        p.error("use 0 to 20 reads and positive repeat and timeout")
    binary = args.awl.resolve()
    with binary.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    meta = dict(probe="awl-loopback-v1", awl_sha256=digest, machine=platform.machine(),
                kernel=platform.release(), python=platform.python_version(), reads=args.reads,
                repeat=args.repeat, timeout_s=args.timeout)
    failed = False
    for index in range(args.repeat):
        try:
            row = trial(binary, args.reads, args.timeout)
        except subprocess.TimeoutExpired:
            row = dict(status="timeout")
        print(json.dumps(dict(meta, attempt=index+1, **row)), flush=True)
        failed |= row["status"] != "ok"
    return failed


if __name__ == "__main__":
    sys.exit(main())
