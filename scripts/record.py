#!/usr/bin/env python3
"""A relay in front of the metering proxy that keeps every request and reply in full, the same way for every harness.

  scripts/record.py --to http://hlab-proxy:18090 --out DIR [--port 18090]     (scripts/record-up.sh starts it)

The bytes pass through unchanged, and the client's hang-up is passed on. DIR/JOB.jsonl gets one line per call: when it
began, when the first and last byte came, the request as the harness sent it, and the reply put together from its pieces.
A request repeats the whole conversation, so a line holds only the messages that differ from the line before: `same` is
the number of messages kept from there. calls() gives them back in full. No headers are kept, so no keys.
`cut` is a reply that did not get through whole, and `by` says who ended it: the server, or the client that hung up.
"""
import argparse
import http.client
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

LOCK, LAST = threading.Lock(), {}
HOP = ("host", "connection", "transfer-encoding", "content-length")


def assemble(data):
    """The reply as one message: joined from an event stream, or the JSON as it is, or the raw text."""
    text = data.decode("utf-8", "replace")
    if not re.search(r"^data:", text, re.M):
        try:
            return {"json": json.loads(text)}
        except ValueError:
            return {"raw": text}
    out = dict(content="", reasoning="", tool_calls=[], finish=None, usage=None)
    calls = {}
    try:
        for line in text.splitlines():
            if not line.startswith("data:") or line[5:].strip() in ("", "[DONE]"):
                continue
            event = json.loads(line[5:])
            out["usage"] = event.get("usage") or out["usage"]
            for choice in event["choices"]:
                delta = choice.get("delta") or {}
                out["content"] += delta.get("content") or ""
                out["reasoning"] += delta.get("reasoning_content") or delta.get("reasoning") or ""
                out["finish"] = choice.get("finish_reason") or out["finish"]
                for c in delta.get("tool_calls") or []:
                    one = calls.setdefault(c.get("index", 0), dict(id=None, name="", arguments=""))
                    one["id"] = c.get("id") or one["id"]
                    one["name"] += (c.get("function") or {}).get("name") or ""
                    one["arguments"] += (c.get("function") or {}).get("arguments") or ""
    except (ValueError, KeyError, TypeError, AttributeError):  # another API's events, or a stream cut mid-line
        return {"raw": text}
    return dict(out, tool_calls=[calls[i] for i in sorted(calls)])


def unfinished(path, status, data):
    """Why this reply is not whole although the connection closed in order, or None. A server that dies may leave just that. Only a
    chat completion's reply is judged: its stream ends with a finish_reason or [DONE], and its plain reply is one JSON object."""
    if status != 200 or not path.split("?")[0].endswith("/chat/completions"):
        return None
    text, ended = data.decode("utf-8", "replace"), False
    if not re.search(r"^data:", text, re.M):
        try:
            json.loads(text)
            return None
        except ValueError:
            return "NotWhole"
    for line in text.splitlines():
        if line.startswith("data:") and (said := line[5:].strip()):
            try:
                event = {} if said == "[DONE]" else json.loads(said)
            except ValueError:
                return "NotWhole"
            if isinstance(event, dict) and event.get("error"):
                return "ErrorInStream"
            choices = event.get("choices") if isinstance(event, dict) else None
            ended = ended or said == "[DONE]" or any(isinstance(c, dict) and c.get("finish_reason") for c in choices or [])
    return None if ended else "NoEnd"


def keep(out, job, line, body):
    try:
        request = json.loads(body)
        messages = request.pop("messages", None)
    except (ValueError, AttributeError):
        request, messages = {"raw": body.decode("utf-8", "replace")}, None
    with LOCK:
        before = LAST.get(job, ([], None))
        if isinstance(messages, list):
            same = next((i for i, (a, b) in enumerate(zip(before[0], messages)) if a != b), min(len(before[0]), len(messages)))
            line.update(same=same, messages=messages[same:])
            if "tools" in request and request["tools"] == before[1]:
                request["tools"] = "same"
            LAST[job] = messages, request["tools"] if request.get("tools") not in (None, "same") else before[1]
        with open(out / f"{job}.jsonl", "a") as f:
            f.write(json.dumps(dict(line, request=request)) + "\n")


def calls(path):
    """Every call in the order it began, each with its whole list of messages."""
    messages, tools, got = [], None, []
    for text in Path(path).read_text().splitlines():
        line = json.loads(text)
        if "same" in line:
            messages = messages[:line["same"]] + line["messages"]
            tools = tools if line["request"].get("tools", "same") == "same" else line["request"]["tools"]
            line.update(new=line["messages"], messages=messages, request=dict(line["request"], tools=tools))
        got.append(line)
    return sorted(got, key=lambda x: x["t0"])


class Relay(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def answer(self, status, data):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/recording":
            return self.answer(200, b'{"recording": true}')
        self.relay()

    def do_POST(self):
        self.relay()

    def relay(self):
        t0, body = time.time(), self.rfile.read(int(self.headers.get("Content-Length") or 0))
        job = re.match(r"/run/([A-Za-z0-9._-]+)/", self.path)
        kept, status, first, cut, error, by = [], 0, None, False, None, None
        up = http.client.HTTPConnection(self.server.to.hostname, self.server.to.port, timeout=1800)
        self.close_connection = True
        try:
            up.request(self.command, self.path, body=body or None,
                       headers={**{k: v for k, v in self.headers.items() if k.lower() not in HOP}, "Content-Length": str(len(body))})
            r = up.getresponse()
            status = r.status
        except (OSError, http.client.HTTPException) as e:
            status, error = 502, type(e).__name__
        try:
            if error:
                self.answer(502, b'{"error": {"message": "the relay got no answer from the proxy"}}')
            else:
                self.send_response(status)
                for k, v in r.getheaders():
                    if k.lower() not in HOP:
                        self.send_header(k, v)
                self.send_header("Transfer-Encoding", "chunked")
                self.send_header("Connection", "close")
                self.end_headers()
                while True:
                    by = "server"  # whoever fails now
                    chunk = r.read1(65536)
                    if not chunk and r.length:  # http.client says nothing when a reply with a stated length ends early
                        raise http.client.IncompleteRead(b"", r.length)
                    by = "client"
                    if not chunk:
                        break
                    first = first or time.time()
                    kept.append(chunk)
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                    self.wfile.flush()
                self.wfile.write(b"0\r\n\r\n")
                by = None
                if error := unfinished(self.path, status, b"".join(kept)):
                    cut, by = True, "server"
        except (OSError, http.client.HTTPException) as e:
            cut, error = True, type(e).__name__
        finally:
            up.close()  # the proxy sees at once that nobody is reading any more
        if self.command == "POST" and job:
            keep(self.server.out, job[1], dict(t0=t0, path=self.path, status=status, first_s=first and round(first - t0, 3),
                                               end_s=round(time.time() - t0, 3), cut=cut, error=error, by=by if cut else None, reply=assemble(b"".join(kept))), body)


def server(to, out, port, host="0.0.0.0"):
    s = ThreadingHTTPServer((host, port), Relay)
    s.to, s.out = urlsplit(to), Path(out)
    return s


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--to", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--port", type=int, default=18090)
    o = p.parse_args()
    server(o.to, o.out, o.port).serve_forever()
