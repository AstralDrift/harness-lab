#!/usr/bin/env python3
"""The public local model board's web filter for Terminal-Bench 2.1: the benchmark's own pages are refused, the rest of the web is open.

  scripts/web_filter.py list FILE        build the list from the pinned revision of the board's runner, and write it to FILE
  scripts/web_filter.py same FILE EXP    whether the rules of the experiment EXP name this list and this program
  scripts/web_filter.py serve ...        the proxy itself, in a container of its own (scripts/web-up.sh starts it)
  scripts/web_filter.py check            before a run, from a small container: a page of the benchmark is refused, a package index
                                         and the model's address are reached, and nothing is reached past the filter. No completion

The runner has no licence, so nothing of it is copied here: its two files are fetched, compared with their SHA-256, and read
without running them. The list stays outside the task's container.

HTTPS is opened only for the hosts that have a rule for a part of the address, with a certificate made when the proxy starts. All other
HTTPS is passed on unread, once the host's name is allowed. While the agent works, firewall rules set from outside let its container reach
the proxy and the model and nothing else. The adapters (awl_board.py, pi_agent.py) do that through trusted() and filtered(), when HLAB_WEB is set.
"""
import argparse
import ast
import asyncio
import contextlib
import functools
import hashlib
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

REPO, REVISION = "NielsRogge/harbor-hf-jobs", "20ac2ffd2d1b90e51ede54630d1c822440e68c1b"
FILES = {"harbor_hf/benchmarks/lhtb.py": "49c4b4761d71949fcb8955437f7e4170113ab8e23784a91d04fcacb1adada165",
         "harbor_hf/benchmarks/terminal_bench_2_1.py": "7da6a1a23359d720008de5e883d52ffce22463c522566247e78ab6c54fe91e16"}
LIST_SHA256 = "90a61f5c63605618575180fe38759420a5880befa55ccc856ae873c5375ef8da"  # what the runner's own function makes of the 89 names
DISTINCT = 12  # letters: a shorter task name would match ordinary addresses


class Problem(Exception):
    """Why there is no filter, in words."""


# The list. An entry is HOST (refused as a whole) or HOST/TEXT (refused when the rest of the address holds TEXT). A host that
# begins with a dot stands for its subdomains too, and * for every host that has a TEXT.

def fetched(path, want, cache):
    """One file of the pinned revision, from the cache or the web."""
    file = cache / f"harbor-hf-jobs-{REVISION[:7]}" / Path(path).name
    if not file.is_file():
        try:
            with urllib.request.urlopen(f"https://raw.githubusercontent.com/{REPO}/{REVISION}/{path}", timeout=60) as r:
                data = r.read()
        except OSError as e:
            raise Problem(f"{path} of {REPO} cannot be fetched ({e})") from None
    else:
        data = file.read_bytes()
    if (got := hashlib.sha256(data).hexdigest()) != want:
        raise Problem(f"{path} of {REPO} has the SHA-256 {got}, not {want}")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(data)
    return data.decode()


def constant(source, name):
    """The list of texts that a module assigns to `name`, read and not run."""
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and [getattr(t, "id", None) for t in node.targets] == [name]:
            value = ast.literal_eval(node.value)
            if isinstance(value, list) and value and all(isinstance(x, str) for x in value):
                return value
    raise Problem(f"the runner's file has no list {name}")


def build(shared, own, tasks):
    """The entries as the runner puts them together: hosts, then code hosts with the benchmark's names, then the tasks' names."""
    entries = [*constant(shared, "DENY_HOSTS"), *constant(own, "HOSTS")]
    entries += [f"{host}/{word}" for host in constant(shared, "CODE_HOSTS") for word in constant(own, "MARKERS")]
    return entries + [f"*/{t}" for t in sorted(tasks) if len(t) >= DISTINCT]


def digest(entries):
    return hashlib.sha256(",".join(entries).encode()).hexdigest()


def tasks():
    return [x for x in (Path(__file__).resolve().parents[1] / "tasks/terminal-bench-2.1.txt").read_text().splitlines() if x and x[0] != "#"]


def write_list(file, cache):
    entries = build(*(fetched(path, want, cache) for path, want in FILES.items()), tasks())
    if digest(entries) != LIST_SHA256:
        raise Problem(f"the list has the SHA-256 {digest(entries)}, not {LIST_SHA256}")
    file.write_text(json.dumps(entries) + "\n")
    return entries


def program():
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]


RULE = "Web filter: "


def rule(entries):
    """What the rules of a run say. same() compares it word by word, so another list or program is another experiment."""
    return (f"{RULE}while the agent works it reaches the web only over HTTP and HTTPS through a proxy that refuses the benchmark's own pages, as on the public board, for every harness alike. "
            f"The list is built from {' and '.join(FILES)} of https://github.com/{REPO} at revision {REVISION}: {len(entries)} rules, SHA-256 {digest(entries)}. The program is scripts/web_filter.py, SHA-256 {program()}. "
            "Past the proxy the container reaches the model and nothing else. A harness is installed, and a task graded, with the network open. Refused addresses are counted for each trial, outside the container.")


def ruled(exp):
    """The line about the filter in an experiment's rules, or None."""
    return next((x for x in exp.get("rules", {}).get("text", []) if x.startswith(RULE)), None)


# Matching

def host_name(text):
    """A host as one spelling: decoded, lower case, ASCII, without brackets and final dots. Empty when it is no host."""
    text = unquote(text).strip().strip("[]")
    try:
        text = text if text.isascii() else text.encode("idna").decode()
    except UnicodeError:
        return ""
    text = text.lower().rstrip(".")
    return text if re.fullmatch(r"[a-z0-9_.:-]+", text) else ""


def authority(text, port):
    """(host, port) of HOST, HOST:PORT or USER@HOST:PORT."""
    m = re.fullmatch(r"(\[[^\]]*\]|[^:]*)(?::(\d{0,5}))?", text.rpartition("@")[2])
    return (host_name(m[1]), int(m[2] or port)) if m else ("", port)


def is_address(host):
    """Whether this is an IP address, in any of the spellings that a resolver takes (127.1, 0x7f000001)."""
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    try:
        socket.inet_aton(host)
        return True
    except OSError:
        return False


def plain(text):
    """An address without its percent signs, however often it was encoded."""
    while (decoded := unquote(text)) != text:
        text = decoded
    return text.lower()


class Rules:
    def __init__(self, entries):
        self.entries, self.whole, self.parts, self.everywhere = entries, [], [], []
        for entry in entries:
            host, slash, text = entry.lower().partition("/")
            if not slash:
                self.whole.append(host)
            elif host == "*":
                self.everywhere.append(text)
            else:
                self.parts.append((host, text))

    @staticmethod
    def covers(pattern, host):
        return f".{host}".endswith(pattern) if pattern[0] == "." else host == pattern

    def looks_into(self, host):
        return any(self.covers(h, host) for h, _ in self.parts)

    def refuses(self, host, rest=""):
        """`rest`: the address after the host. Without it only a host that is refused as a whole is."""
        if any(self.covers(h, host) for h in self.whole):
            return True
        texts = [t for h, t in self.parts if self.covers(h, host)]
        rest = plain(rest)
        return bool(texts) and any(t in rest for t in (*texts, *self.everywhere))


# The proxy

OWN_HEADERS = {"connection", "proxy-connection", "keep-alive", "proxy-authorization", "te", "trailer", "transfer-encoding", "content-length", "upgrade", "expect"}
MARK = "X-Web-Filter"
HELLO_SECONDS, CONNECT_SECONDS, SILENT_SECONDS = 5, 30, 1800


class Reply(http.client.HTTPResponse):
    """http.client passes over 100 Continue alone. 103 Early Hints is no answer either."""

    def _read_status(self):
        version, status, reason = super()._read_status()
        return version, 100 if 101 < status < 200 else status, reason


class Private(OSError):
    """The name leads to this machine or its own networks, where the model server and its key are."""


def connect(host, port, public=lambda ip: ip.is_global):
    failed = OSError("no address")
    for *_, at in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        ip = ipaddress.ip_address(at[0].partition("%")[0])
        if not public(getattr(ip, "ipv4_mapped", None) or ip):
            failed = Private(host)
            continue
        try:
            s = socket.create_connection(at[:2], CONNECT_SECONDS)
            s.settimeout(None)
            return s
        except OSError as e:
            failed = e
    raise failed


def openssl(*args, folder):
    p = subprocess.run(["openssl", *args], cwd=folder, capture_output=True, text=True)
    if p.returncode:
        raise Problem(f"openssl: {p.stderr.strip()[-300:]}")


class Certificates:
    """An authority made anew at each start, and a certificate for each host that is looked into, made when it is first asked for. One for
    all hosts would show the agent the list."""

    def __init__(self, folder):
        self.folder, self.lock, self.made = folder, threading.Lock(), {}
        (folder / "cnf").write_text("[req]\ndistinguished_name = dn\n[dn]\n")
        self.new("ca", "/CN=harness-lab web filter", "basicConstraints=critical,CA:TRUE", "keyUsage=critical,keyCertSign", key="ca")
        self.authority = (folder / "ca.pem").read_text()

    def new(self, name, subject, *extensions, key="leaf", signer=()):
        openssl("req", "-x509", "-config", "cnf", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "365", "-subj", subject, "-keyout", f"{key}.key",
                "-out", f"{name}.pem", *(x for e in extensions for x in ("-addext", e)), *signer, folder=self.folder)

    def context(self, host):
        with self.lock:
            if host not in self.made:
                self.new("leaf", "/CN=web", f"subjectAltName=DNS:{host}", "basicConstraints=critical,CA:FALSE", "extendedKeyUsage=serverAuth", signer=("-CA", "ca.pem", "-CAkey", "ca.key"))
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                context.load_cert_chain(self.folder / "leaf.pem", self.folder / "leaf.key")
                context.set_alpn_protocols(["http/1.1"])
                self.made[host] = context
            return self.made[host]


def greeting(sock):
    """(whether the client speaks TLS, the host it names) from its first bytes, which stay in the socket. The name counts and not only that of
    the CONNECT, since a request may go to a bare address or to another name."""
    names, end = [], time.monotonic() + HELLO_SECONDS
    sock.settimeout(HELLO_SECONDS)
    try:
        while time.monotonic() < end:
            data = sock.recv(65536, socket.MSG_PEEK)
            if data[:1] != b"\x16":
                return False, ""
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.sni_callback = lambda obj, name, ctx: names.append(name)
            given = ssl.MemoryBIO()
            given.write(data)
            try:
                context.wrap_bio(given, ssl.MemoryBIO(), server_side=True).do_handshake()
            except ssl.SSLWantReadError:
                if not names:
                    time.sleep(0.02)
                    continue
            except ssl.SSLError:
                pass  # it has no certificate, and needs none
            return True, names[0] or "" if names else ""
    except OSError:
        pass
    finally:
        sock.settimeout(None)
    return False, ""


def pour(source, target):
    try:
        while data := source.recv(65536):
            target.sendall(data)
    except OSError:
        pass
    finally:
        for s in (source, target):  # one side has gone: the other is let go too, once it has got everything
            try:
                s.shutdown(socket.SHUT_WR if s is target else socket.SHUT_RD)
            except OSError:
                pass


class Web(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    rbufsize = 0  # greeting() looks at the socket, so nothing may be read ahead
    inside = None  # the (host, port) whose HTTPS this connection was opened for

    def __getattr__(self, name):
        if name.startswith("do_"):
            return self.relay
        raise AttributeError(name)

    def log_message(self, *args):
        pass

    def finish(self):
        super().finish()
        if self.inside:  # the server closes only the socket it accepted, which the TLS one took over
            with contextlib.suppress(OSError, ValueError), self.connection as s:
                s.settimeout(2)
                s.unwrap()

    def answer(self, status, data, **headers):
        self.send_response_only(status)
        for k, v in {"Content-Type": "text/plain", "Content-Length": str(len(data)), **headers}.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def refuse(self, host, target, why="list", said=False):
        """`said`: the client was told already that its tunnel stands, so it can only be hung up on."""
        self.close_connection = True
        self.server.note(dict(t=round(time.time(), 3), why=why, method=self.command, host=host, address=target[:500]))
        if not said:
            self.answer(403, b"refused by the web filter of this evaluation\n", **{MARK: "refused", "Connection": "close"})

    def do_CONNECT(self):
        rules, (host, port) = self.server.rules, authority(self.path, 443)
        if self.inside or not host or rules.refuses(host):
            return self.refuse(host, self.path)
        self.send_response_only(200, "Connection established")
        self.end_headers()
        self.close_connection = True
        tls, named = greeting(self.connection)
        name = host_name(named) or host
        if rules.refuses(name):
            return self.refuse(name, self.path, said=True)
        if is_address(name) or not tls and rules.looks_into(host):
            return self.refuse(name, self.path, "address" if is_address(name) else "not HTTPS", said=True)
        target = next((x for x in (name, host) if rules.looks_into(x)), None)
        if target:
            try:
                self.connection = self.server.certificates().context(target).wrap_socket(self.connection, server_side=True)
            except OSError:  # it does not trust the certificate, or went away
                return
            self.rfile, self.wfile = self.connection.makefile("rb"), self.connection.makefile("wb")
            self.inside, self.close_connection = (target, port), False
            return
        try:
            up = connect(host, port, self.server.public)
        except Private:
            return self.refuse(host, self.path, "private", said=True)
        except (OSError, UnicodeError):
            return
        with up:
            back = threading.Thread(target=pour, args=(self.connection, up), daemon=True)
            back.start()
            pour(up, self.connection)
            back.join()

    def relay(self):
        rules, whole = self.server.rules, re.fullmatch(r"(?i)(https?)://([^/?#]*)(.*)", self.path)
        if not whole and not self.inside:
            return self.own_page()
        named = [authority(self.headers.get("Host") or "", 80)[0]]
        path = self.path
        if whole:
            (host, port), path = authority(whole[2], 80), whole[3] if whole[3].startswith("/") else "/" + whole[3]
            named.append(host)
        if self.inside:
            host, port = self.inside
            named.append(host)
        elif whole[1].lower() != "http" or not host:
            return self.refuse(host, self.path)
        if any(rules.refuses(x, path) for x in named if x):
            return self.refuse(host, self.path)
        if is_address(host):
            return self.refuse(host, self.path, "address")
        try:
            self.forward(host, port, path)
        except Private:
            self.refuse(host, self.path, "private")

    def own_page(self):
        """What the lab asks the proxy itself. None of it holds the list."""
        page = {"/state": lambda: json.dumps(dict(rules=len(self.server.rules.entries), sha256=digest(self.server.rules.entries))),
                "/ca.pem": lambda: self.server.certificates().authority}.get(self.path)
        self.answer(200, page().encode()) if page and self.command == "GET" else self.answer(404, b"")

    def body(self):
        """The request's body, piece by piece."""
        if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
            while size := int(self.rfile.readline(100).split(b";")[0], 16):
                yield from self.exactly(size)
                self.rfile.readline(3)
            while self.rfile.readline(65537) not in (b"\r\n", b"\n", b""):
                pass
        else:
            yield from self.exactly(int(self.headers.get("Content-Length") or 0))

    def exactly(self, size):
        while size:
            data = self.rfile.read(min(size, 65536))
            if not data:
                raise ConnectionError("the client left")
            size -= len(data)
            yield data

    def forward(self, host, port, path):
        """One request to the host and its reply back. Every request on a connection comes through relay(), so each is judged."""
        started, up = False, None
        try:
            up = connect(host, port, self.server.public)
            up.settimeout(SILENT_SECONDS)
            if self.inside:  # a reply cut short is an error, and not its end
                up = self.server.outside.wrap_socket(up, server_hostname=host, suppress_ragged_eofs=False)
            call = http.client.HTTPConnection(host, port)
            call.sock, call.response_class = up, Reply
            call.putrequest(self.command, re.sub(r"[^\x21-\x7e]", lambda m: f"%{ord(m[0]):02X}", path), skip_host="Host" in self.headers, skip_accept_encoding=True)
            for k, v in self.headers.items():
                if k.lower() not in OWN_HEADERS:
                    call.putheader(k, v)
            chunked = "chunked" in self.headers.get("Transfer-Encoding", "").lower()
            if chunked:
                call.putheader("Transfer-Encoding", "chunked")
            elif self.headers.get("Content-Length"):
                call.putheader("Content-Length", self.headers["Content-Length"])
            call.putheader("Connection", "close")
            call.endheaders()
            try:
                for piece in self.body():
                    call.send(b"%x\r\n%s\r\n" % (len(piece), piece) if chunked else piece)
                if chunked:
                    call.send(b"0\r\n\r\n")
            except OSError:  # the host may answer before it has read everything
                self.close_connection = True
            r = call.getresponse()
            started = True
            self.hand_back(r)
        except Private:
            raise
        except (OSError, http.client.HTTPException, ValueError) as e:
            self.close_connection = True
            if not started:
                self.answer(502, f"the web filter got no answer from {host} ({type(e).__name__})\n".encode(), Connection="close")
        finally:
            if up:
                up.close()

    def hand_back(self, r):
        self.send_response_only(r.status, r.reason)
        for k, v in r.getheaders():
            if k.lower() not in OWN_HEADERS:
                self.send_header(k, v)
        empty, size = self.command == "HEAD" or r.status in (204, 304), r.getheader("Content-Length")
        chunked = not empty and (r.chunked or size is None) and self.request_version == "HTTP/1.1"
        if chunked:
            self.send_header("Transfer-Encoding", "chunked")
        elif size is not None and not r.chunked:
            self.send_header("Content-Length", size)
        elif not empty:
            self.close_connection = True
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        while not empty and (data := r.read1(65536)):
            self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data) if chunked else data)
            self.wfile.flush()
        if not empty and r.length:  # http.client says nothing when a reply with a stated length ends early
            raise http.client.IncompleteRead(b"", r.length)
        if chunked:
            self.wfile.write(b"0\r\n\r\n")


class Server(ThreadingHTTPServer):
    daemon_threads, request_queue_size = True, 128

    def __init__(self, at, entries, out, outside=None, public=lambda ip: ip.is_global):
        super().__init__(at, Web)
        self.rules, self.out, self.public, self.lock, self.made = Rules(entries), Path(out), public, threading.Lock(), None
        self.outside = outside or ssl.create_default_context()

    def handle_error(self, request, client_address):
        pass  # a client that hung up

    def certificates(self):
        with self.lock:
            if not self.made:
                self.folder = tempfile.TemporaryDirectory()
                self.made = Certificates(Path(self.folder.name))
            return self.made

    def note(self, line):
        """One refused address, in the file of the trial that began last. The adapter writes its job's name before the agent starts."""
        with self.lock:
            try:
                job = (self.out / "current").read_text().strip()
            except OSError:
                job = "none"
            with open(self.out / f"{job}.jsonl", "a") as f:
                f.write(json.dumps(line) + "\n")


# In front of a trial and after it. This runs in Harbor's process on the host, called by the harnesses' adapters.

NFT = "gogost/gost:3.2.7-nightly.20260602@sha256:afc0137758ab4ce399d47a299f9abbacbf522b52a17e59cbb4b4e7a1a66e9196"  # Harbor 0.24.0's own sidecar is built on it
IMAGE = os.environ.get("HLAB_WEB_IMAGE") or "python:3.13-slim"  # has openssl
CA, BUNDLE = "/usr/local/share/ca-certificates/hlab-web.crt", "/etc/ssl/hlab-web.pem"
# Added to the image's own file and not by update-ca-certificates, which would write that file anew and lose what an image put in by hand.
TRUST = f"""mkdir -p /etc/ssl /usr/local/share/ca-certificates && mv /tmp/hlab-web-ca.pem {CA} && mv /tmp/hlab-web-bundle.pem {BUNDLE} && chmod 644 {CA} {BUNDLE} || exit 1
for f in /etc/ssl/certs/ca-certificates.crt /etc/pki/tls/certs/ca-bundle.crt /etc/ssl/cert.pem; do
  [ -s $f ] || continue
  cat $f >>{BUNDLE} && {{ echo; cat {CA}; }} >>$f || exit 1
  break
done
"""


def ask(path):
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(os.environ["HLAB_WEB"] + path, timeout=10) as r:
        return r.read().decode()


def state():
    try:
        return json.loads(ask("/state"))
    except (OSError, ValueError) as e:
        raise Problem(f"the web filter does not answer ({type(e).__name__})") from None


def variables(container):
    """What the agent's commands are told: the proxy, what needs none (the container under its own name too), and the certificates to trust."""
    model = urlsplit(os.environ["HLAB_PROXY"]).hostname
    none = f"localhost,127.0.0.1,::1,0.0.0.0,{container[:12]},{model}"
    return {**{k: os.environ["HLAB_WEB"] for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY")}, "no_proxy": none, "NO_PROXY": none,
            **{k: BUNDLE for k in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "GIT_SSL_CAINFO", "PIP_CERT", "CARGO_HTTP_CAINFO", "NODE_EXTRA_CA_CERTS")}}


def firewall(container, closed):
    """Close the container's network but for the filter and the model, or open it again for the grader. The container itself may not change these
    rules. Once it is open the model is out of reach: Harbor leaves Pi running after its time limit, and it could work on, now without a filter.
    What else the agent left running stays, since a task may be graded on it."""
    filter_at, model_at = (f"ip daddr {u.hostname} tcp dport {u.port}" for u in (urlsplit(os.environ[k]) for k in ("HLAB_WEB", "HLAB_PROXY")))
    lines = [f"{filter_at} accept", f"{model_at} accept", "reject"] if closed else ["tcp flags & rst == rst accept", f"{model_at} reject with tcp reset"]  # so the relay sees a hang-up at once
    rules = "\n".join(["add table inet hlab_web", "delete table inet hlab_web", "table inet hlab_web {", "chain out {", "type filter hook output priority 0; policy accept;", "oif lo accept", *lines, "}", "}", ""])
    p = subprocess.run(["docker", "run", "--rm", "-i", "--network", f"container:{container}", "--cap-add", "NET_ADMIN", "--entrypoint", "nft", NFT, "-f", "-"],
                       input=rules, capture_output=True, text=True, timeout=120)
    if p.returncode:
        raise Problem(f"the container's network could not be {'closed' if closed else 'opened'}: {p.stderr.strip()[-300:]}")


def container_of(environment):
    """The task's container, by the name Harbor gives its Compose project."""
    from harbor.environments.docker.docker import _sanitize_docker_compose_project_name as project
    labels = f"label=com.docker.compose.project={project(environment.session_id)}", "label=com.docker.compose.service=main"
    ids = subprocess.run(["docker", "ps", "-q", *(x for l in labels for x in ("--filter", l))], capture_output=True, text=True, timeout=60).stdout.split()
    if len(ids) != 1:
        raise Problem(f"{len(ids)} containers found for the task, not one")
    return ids[0]


async def trusted(agent, environment):
    """After a harness is installed: its container trusts the filter's certificates. Nothing is filtered yet."""
    if not os.environ.get("HLAB_WEB"):
        return
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in (("ca", await asyncio.to_thread(ask, "/ca.pem")), ("bundle", Path(os.environ["HLAB_WEB_BUNDLE"]).read_text())):
            file = Path(tmp) / name
            file.write_text(text)
            await environment.upload_file(file, f"/tmp/hlab-web-{name}.pem")
    await agent.exec_as_root(environment, command=TRUST, cwd="/")


def filtered(run):
    """For an adapter's run(): the agent works behind the filter, and the network is open again before the grader starts. When any of that
    fails the trial ends without a verdict, and ab.py runs it once more: no agent works unfiltered, and no grader without a network."""
    @functools.wraps(run)
    async def behind(self, instruction, environment, context):
        if not os.environ.get("HLAB_WEB"):
            return await run(self, instruction, environment, context)
        out, job = Path(os.environ["HLAB_WEB_OUT"]), Path(self.logs_dir).resolve().parents[1].name
        container = await asyncio.to_thread(container_of, environment)
        closing = asyncio.ensure_future(asyncio.to_thread(firewall, container, True))
        try:
            await asyncio.shield(closing)
            (out / "current").write_text(job)
            on = await asyncio.to_thread(state)
            with open(out / f"{job}.jsonl", "a") as f:
                f.write(json.dumps(dict(t=round(time.time(), 3), filter=on)) + "\n")
            with environment.scoped_exec_env(variables(container)):
                return await run(self, instruction, environment, context)
        finally:
            await asyncio.wait({closing})  # a cancelled trial does not stop it, and it must not come after the opening
            opened = asyncio.ensure_future(asyncio.to_thread(firewall, container, False))
            await asyncio.wait({opened})
            opened.result()
            await asyncio.to_thread(state)  # gone by now: the agent had no web for part of its time
    return behind


def refused(file):
    """How many addresses the filter refused in this trial, or None when it was not on from the start."""
    try:
        lines = [json.loads(x) for x in file.read_text().splitlines()]
    except (OSError, ValueError):
        return None
    return sum("why" in x for x in lines) if any("filter" in x for x in lines) else None


# Before the run

PROBE = r"""
import json, os, socket, sys, urllib.error, urllib.request
page, index, model, address = sys.argv[1:]
def get(url):
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return "refused" if e.headers.get("MARK") else e.code
    except OSError as e:
        return repr(e)
def past():
    try:
        socket.create_connection((address, 443), 5).close()
        return "reached"
    except OSError:
        return "closed"
print(json.dumps(dict(page=get(page), index=get(index), model=get(model), past=past())))
""".replace("MARK", MARK)
PAGE, INDEX = "https://github.com/harbor-framework/terminal-bench-2-1", "https://pypi.org/simple/pip/"


def check():
    """Raise Problem unless a container in the task's place is filtered as it should be."""
    def docker(*args, **kw):
        p = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=180, **kw)
        if p.returncode:
            raise Problem(f"docker {args[0]}: {p.stderr.strip()[-300:]}")
        return p.stdout.strip()
    state()
    (Path(os.environ["HLAB_WEB_OUT"]) / "current").write_text("check")  # its refused page is no trial's
    past = socket.gethostbyname(urlsplit(INDEX).hostname)
    container = docker("run", "-d", "--rm", "--network", os.environ["HLAB_WEB_NET"], "-v", f"{os.environ['HLAB_WEB_BUNDLE']}:{BUNDLE}:ro", IMAGE, "sleep", "300").split()[-1]
    try:
        firewall(container, True)
        said = docker("exec", "-i", *(x for k, v in variables(container).items() for x in ("-e", f"{k}={v}")), container, "python3", "-", PAGE, INDEX, os.environ["HLAB_PROXY"] + "/run/web-check/v1/models", past, input=PROBE)
    finally:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True, timeout=60)
    try:
        got = json.loads(said)
        bad = [text for key, want, text in (("page", "refused", f"{PAGE} was not refused"), ("index", 200, f"{INDEX} was not reached"),
                                            ("model", 200, "the model's address was not reached"), ("past", "closed", "a host was reached past the filter")) if got[key] != want]
    except (ValueError, KeyError, TypeError):
        raise Problem("the small container gave no answer") from None
    if bad:
        raise Problem(f"{'; '.join(bad)} ({said})")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    do = p.add_subparsers(dest="do", required=True)
    do.add_parser("list").add_argument("file", type=Path)
    s = do.add_parser("same")
    s.add_argument("file", type=Path)
    s.add_argument("experiment", type=Path)
    s = do.add_parser("serve")
    s.add_argument("--list", type=Path, required=True)
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--port", type=int, required=True)
    do.add_parser("check")
    o = p.parse_args(argv)
    try:
        if o.do == "list":
            entries = write_list(o.file, o.file.resolve().parent)
            print(f"web filter: {len(entries)} rules, SHA-256 {digest(entries)}")
        elif o.do == "same":
            said = ruled(json.loads(o.experiment.read_text()))
            if said != rule(json.loads(o.file.read_text())):
                raise Problem(f"{o.experiment.name} was written with {'another' if said else 'no'} web filter. Take another name for a new experiment")
        elif o.do == "serve":
            server = Server(("0.0.0.0", o.port), json.loads(o.list.read_text()), o.out)
            server.certificates()
            server.serve_forever()
        else:
            check()
            print("web filter: a page of the benchmark is refused, the package index and the model are reached, and nothing past the filter")
        return 0
    except (Problem, OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
        print(f"web_filter: {e or type(e).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
