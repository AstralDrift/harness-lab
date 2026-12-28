"""The web filter of a full Terminal-Bench 2.1 run: its list, what it refuses, and what happens around a trial. No Docker, no internet."""
import asyncio
import contextlib
import hashlib
import json
import os
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import types
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import TestCase, mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import versus
import web_filter

# Made up in the form of the runner's two files. A name that would run code shows that they are only read.
SHARED = 'import nothing_there\nDENY_HOSTS = ["mirror.test", ".search.test"]\nMARKERS = ["other"]\nCODE_HOSTS = ["code.test", ".hub.test"]\nraise SystemExit\n'
OWN = 'MARKERS = ["the-bench", "bench_org"]\nHOSTS = [".bench.test"]\n'
ENTRIES = ["mirror.test", ".search.test", ".bench.test", "code.test/the-bench", "code.test/bench_org", ".hub.test/the-bench", ".hub.test/bench_org", "*/a-long-task-name"]


class List(TestCase):
    def test_it_is_put_together_as_the_runner_does(self):
        self.assertEqual(web_filter.build(SHARED, OWN, ["short", "a-long-task-name"]), ENTRIES)

    def test_a_file_without_the_lists_is_refused(self):
        for text in ("", "HOSTS = make()\n", "HOSTS = [1]\n", "HOSTS = []\n"):
            with self.assertRaises((web_filter.Problem, ValueError)):
                web_filter.build(SHARED, 'MARKERS = ["x"]\n' + text, [])

    def test_a_changed_file_and_a_changed_list_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / f"harbor-hf-jobs-{web_filter.REVISION[:7]}"
            folder.mkdir()
            sums = {}
            for path, text in zip(web_filter.FILES, (SHARED, OWN)):
                (folder / Path(path).name).write_text(text)
                sums[path] = hashlib.sha256(text.encode()).hexdigest()
            file, err = Path(tmp) / "list.json", tempfile.TemporaryFile("w+")
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(None):
                self.assertEqual(web_filter.main(["list", str(file)]), 1)
                with mock.patch.object(web_filter, "FILES", sums):
                    self.assertEqual(web_filter.main(["list", str(file)]), 1)
                    self.assertFalse(file.exists())
                    with mock.patch.object(web_filter, "digest", return_value=web_filter.LIST_SHA256):
                        self.assertEqual(web_filter.main(["list", str(file)]), 0)
            err.seek(0)
            self.assertRegex(err.read(), "has the SHA-256 .*, not (?s:.*)the list has the SHA-256")
            self.assertIn("*/adaptive-rejection-sampler", json.loads(file.read_text()))

    def test_the_rules_of_a_run_name_it(self):
        text = versus.board_rules(["x"], 1, ["awl"], web=ENTRIES)["text"]
        said = web_filter.ruled(dict(rules=dict(text=text)))
        for part in (web_filter.REVISION, "8 rules", web_filter.digest(ENTRIES), web_filter.program()):
            self.assertIn(part, said)
        self.assertNotIn("a-long-task-name", " ".join(text))
        self.assertNotIn("through a filter. How many", " ".join(text))
        self.assertIsNone(web_filter.ruled(dict(rules=versus.board_rules(["x"], 1, ["awl"]))))

    def test_an_experiment_with_another_filter_or_none_does_not_go_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            file, exp = Path(tmp) / "list.json", Path(tmp) / "exp.json"
            file.write_text(json.dumps(ENTRIES))
            for web, code in ((ENTRIES, 0), (ENTRIES[1:], 1), (None, 1)):
                exp.write_text(json.dumps(dict(rules=versus.board_rules(["x"], 1, ["awl"], web=web))))
                with contextlib.redirect_stderr(None):
                    self.assertEqual(web_filter.main(["same", str(file), str(exp)]), code)


class Matching(TestCase):
    rules = web_filter.Rules(ENTRIES)

    def refused(self, address):
        host, _, rest = address.partition("/")
        return self.rules.refuses(web_filter.authority(host, 443)[0], "/" + rest)

    def test_refused(self):
        for address in ("mirror.test/", "search.test/x", "a.b.search.test/", "bench.test/", "code.test/u/the-bench-2", "CODE.Test/U/The-Bench", "code.test:443/the-bench", "code.test./the-bench",
                        "code.test/%74he-bench", "code.test/%2574he-bench", "code.test/%25252574he-bench", "code.test/s?q=the-bench", "x.hub.test/bench_org/y", "hub.test/the-bench",
                        "code.test/fork/tasks/a-long-task-name/x", "me" "@code.test/the-bench", "ｃode.test/the-bench", "code%2etest/the-bench"):
            self.assertTrue(self.refused(address), address)

    def test_passed(self):
        for address in ("code.test/", "code.test/u/repo", "xcode.test/the-bench", "code.test.evil/the-bench", "packages.test/a-long-task-name", "packages.test/the-bench", "notsearch.test/", "x.mirror.test/"):
            self.assertFalse(self.refused(address), address)

    def test_an_address_in_every_spelling(self):
        for host in ("127.0.0.1", "127.1", "2130706433", "0x7f000001", "0177.0.0.1", "::1"):
            self.assertTrue(web_filter.is_address(web_filter.host_name(host)), host)
        self.assertEqual(web_filter.authority("[::1]:80", 1), ("::1", 80))
        for host in ("code.test", "1.2.3.4.test", "a-1"):
            self.assertFalse(web_filter.is_address(host), host)


class Site(BaseHTTPRequestHandler):
    """Every host of the made-up web."""
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/moved":
            self.send_response(302)
            self.send_header("Location", "https://code.test/the-bench")
            self.send_header("Content-Length", "0")
            return self.end_headers()
        data = f"{self.command} {self.headers['Host']} {self.path}".encode()
        if self.path == "/hints":
            self.wfile.write(b"HTTP/1.1 103 Early Hints\r\nLink: x\r\n\r\n")
        self.send_response(200)
        if self.path == "/pieces":
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            return self.wfile.write(b"5\r\nfirst\r\n4\r\nlast\r\n0\r\n\r\n")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if self.headers.get("Transfer-Encoding"):
            data = b""
            while size := int(self.rfile.readline(), 16):
                data += self.rfile.read(size)
                self.rfile.readline()
            self.rfile.readline()
        else:
            data = self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data[::-1])


class Proxy(TestCase):
    """The proxy in front of a made-up web, spoken to as curl, pip and git speak to one."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.out = Path(cls.tmp.name) / "out"
        cls.out.mkdir()
        (Path(cls.tmp.name) / "web").mkdir()
        try:
            outside = web_filter.Certificates(Path(cls.tmp.name) / "web")
        except FileNotFoundError:
            raise cls.failureException("the filter's tests need openssl") if os.environ.get("CI") else __import__("unittest").SkipTest("no openssl")
        cls.sites, trust = {}, ssl.create_default_context(cadata=outside.authority)
        for port in (80, 443):
            site = ThreadingHTTPServer(("127.0.0.1", 0), Site)
            if port == 443:
                (Path(cls.tmp.name) / "web/leaf.pem").unlink(missing_ok=True)
                names = "subjectAltName=DNS:code.test,DNS:packages.test,DNS:x.hub.test"
                outside.new("leaf", "/CN=web", names, "basicConstraints=critical,CA:FALSE", signer=("-CA", "ca.pem", "-CAkey", "ca.key"))
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                context.load_cert_chain(Path(cls.tmp.name) / "web/leaf.pem", Path(cls.tmp.name) / "web/leaf.key")
                site.socket = context.wrap_socket(site.socket, server_side=True)
            cls.sites[port] = site
        real = socket.create_connection
        cls.asked = []

        def lookup(host, port, **kw):
            cls.asked.append(host)
            if not host.endswith(".test"):
                raise OSError("no such host")
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.1" if host == "inside.test" else "93.184.216.34", port))]
        cls.web = web_filter.Server(("127.0.0.1", 0), ENTRIES, cls.out, outside=trust)
        fake = types.SimpleNamespace(**{k: getattr(socket, k) for k in ("SOCK_STREAM", "MSG_PEEK", "SHUT_WR", "SHUT_RD", "inet_aton")}, getaddrinfo=lookup,
                                     create_connection=lambda at, seconds: real(("127.0.0.1", cls.sites[at[1]].server_port), seconds))
        p = mock.patch.object(web_filter, "socket", fake)
        p.start()
        cls.addClassCleanup(p.stop)
        for s in (*cls.sites.values(), cls.web):
            threading.Thread(target=s.serve_forever, args=(0.01,), daemon=True).start()
            cls.addClassCleanup(s.server_close)
            cls.addClassCleanup(s.shutdown)
        cls.at = f"http://127.0.0.1:{cls.web.server_port}"
        cls.trust = ssl.create_default_context(cadata=cls.web.certificates().authority + outside.authority)

    def setUp(self):
        self.asked.clear()
        (self.out / "current").write_text(self.id().rpartition(".")[2])

    def notes(self):
        file = self.out / f"{self.id().rpartition('.')[2]}.jsonl"
        return [json.loads(x) for x in file.read_text().splitlines()] if file.exists() else []

    def get(self, url, data=None, **headers):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": self.at, "https": self.at}), urllib.request.HTTPSHandler(context=self.trust))
        try:
            with opener.open(urllib.request.Request(url, data, headers), timeout=20) as r:
                return r.read().decode()
        except urllib.error.HTTPError as e:
            return "refused" if e.headers.get(web_filter.MARK) else e.code
        except OSError as e:
            return "refused" if "403" in str(e) else "hung up"

    def raw(self, text, tls=None, then=b""):
        """The bytes as they are. `tls`: the name for the handshake inside the tunnel, "" for none."""
        with socket.create_connection(("127.0.0.1", self.web.server_port), 20) as s:
            s.sendall(text.encode())
            if tls is None:
                got = b""
                while data := s.recv(65536):
                    got += data
                return got.decode()
            self.assertIn(b" 200 ", s.recv(200))
            context = ssl._create_unverified_context()
            try:
                with context.wrap_socket(s, server_hostname=tls or None) as t:
                    t.sendall(then)
                    got = b""
                    while data := t.recv(65536):
                        got += data
                    return got.decode()
            except OSError:
                return "hung up"

    def test_what_passes(self):
        self.assertEqual(self.get("http://packages.test/simple/pip"), "GET packages.test /simple/pip")
        self.assertEqual(self.get("https://packages.test/a-long-task-name"), "GET packages.test /a-long-task-name")  # unread, as on the board
        self.assertEqual(self.get("https://code.test/u/repo?x=%20"), "GET code.test /u/repo?x=%20")
        self.assertEqual(self.get("https://x.hub.test/pieces"), "firstlast")
        self.assertEqual(self.get("https://code.test/hints"), "GET code.test /hints")
        self.assertEqual(self.get("https://code.test/u/repo", b"abc" * 50000), "cba" * 50000)
        self.assertEqual(self.get("https://code.test/u/repo", iter([b"ab", b"cd"])), "dcba")
        self.assertEqual(self.get("https://nowhere.example/"), "hung up")
        self.assertEqual(self.notes(), [])

    def test_what_is_refused_is_noted_and_never_asked_for(self):
        for url in ("https://mirror.test/", "http://mirror.test/", "https://BENCH.test/x", "https://code.test/the-bench", "https://CODE.TEST/The-Bench", "https://code.test:443/x/the-bench",
                    "https://code.test/%74he-bench", "https://code.test/%2574he-bench", "https://code.test/x/a-long-task-name", "http://code.test/the-bench", "http://93.184.216.34/x", "http://1572395042/"):
            before = len(self.notes())
            self.assertEqual(self.get(url), "refused", url)
            self.assertEqual(len(self.notes()), before + 1, url)
        self.assertEqual(self.asked, [])
        self.assertEqual({x["why"] for x in self.notes()}, {"list", "address"})

    def test_a_redirect_is_judged_like_any_request(self):
        for scheme in ("http", "https"):
            self.assertEqual(self.get(f"{scheme}://code.test/moved"), "refused")
        self.assertEqual([x["address"] for x in self.notes()], ["/the-bench"] * 2)

    def test_the_name_inside_the_tunnel_counts(self):
        bare = "CONNECT 93.184.216.34:443 HTTP/1.1\r\n\r\n"
        ask = b"GET /the-bench HTTP/1.1\r\nHost: %s\r\nConnection: close\r\n\r\n"
        self.assertEqual(self.raw(bare, "", ask % b"code.test"), "hung up")
        self.assertEqual(self.raw(bare, "mirror.test", ask % b"mirror.test"), "hung up")
        self.assertIn(" 403 ", self.raw(bare, "code.test", ask % b"code.test"))
        self.assertIn(" 403 ", self.raw("CONNECT x.hub.test:443 HTTP/1.1\r\n\r\n", "x.hub.test", ask % b"code.test"))
        self.assertIn(" 403 ", self.raw("CONNECT packages.test:443 HTTP/1.1\r\n\r\n", "code.test", ask % b"code.test"))
        self.assertEqual(len(self.notes()), 5)
        self.assertEqual(self.asked, [])

    def test_no_other_protocol_reaches_a_host_with_rules(self):
        self.assertTrue(self.raw("CONNECT code.test:443 HTTP/1.1\r\n\r\nSSH-2.0-x\r\n").endswith("\r\n\r\n"))
        self.assertEqual([x["why"] for x in self.notes()], ["not HTTPS"])

    def test_every_request_on_a_connection_is_judged(self):
        both = "GET http://code.test/u HTTP/1.1\r\nHost: code.test\r\n\r\nGET http://code.test/the-bench HTTP/1.1\r\nHost: code.test\r\n\r\n"
        got = self.raw(both)
        self.assertLess(got.index("GET code.test /u"), got.index(" 403 "))
        self.assertIn(" 403 ", self.raw("GET http://packages.test/the-bench HTTP/1.1\r\nHost: code.test\r\n\r\n"))

    def test_the_labs_own_networks_are_out_of_reach(self):
        self.assertEqual((self.get("http://inside.test/"), self.get("https://inside.test/")), ("refused", "hung up"))
        self.assertEqual([x["why"] for x in self.notes()], ["private"] * 2)

    def test_its_own_pages_do_not_tell_the_list(self):
        page = lambda path: self.raw(f"GET {path} HTTP/1.1\r\nConnection: close\r\n\r\n")
        self.assertIn(json.dumps(dict(rules=8, sha256=web_filter.digest(ENTRIES))), page("/state"))
        self.assertIn("BEGIN CERTIFICATE", page("/ca.pem"))
        self.assertIn(" 404 ", page("/list.json"))
        with socket.create_connection(("127.0.0.1", self.web.server_port), 20) as s:
            s.sendall(b"CONNECT code.test:443 HTTP/1.1\r\n\r\n")
            s.recv(200)
            with self.trust.wrap_socket(s, server_hostname="code.test") as t:
                self.assertEqual(t.getpeercert()["subjectAltName"], (("DNS", "code.test"),))


class Trial(TestCase):
    """What an adapter does around the agent. Docker is made up."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out, self.did, self.fails, self.on = Path(tmp.name), [], None, True
        (self.out / "bundle").write_text("public\n")

        def firewall(container, closed):
            self.did.append("close" if closed else "open")
            if self.fails == self.did[-1]:
                raise web_filter.Problem(self.fails)

        def state():
            if not self.on:
                raise web_filter.Problem("gone")
            return dict(rules=8)
        for p in (mock.patch.dict(os.environ, HLAB_WEB="http://10.0.0.8:18091", HLAB_PROXY="http://10.0.0.9:18090", HLAB_WEB_OUT=str(self.out), HLAB_WEB_BUNDLE=str(self.out / "bundle")),
                  mock.patch.object(web_filter, "firewall", firewall), mock.patch.object(web_filter, "container_of", lambda environment: "c"), mock.patch.object(web_filter, "state", state)):
            p.start()
            self.addCleanup(p.stop)

    def trial(self, ends=None):
        return asyncio.run(self.behind(ends))

    def behind(self, ends=None):
        case = self

        class Environment:
            env = None

            @contextlib.contextmanager
            def scoped_exec_env(self, env):
                self.env = env
                yield
                self.env = None

        class Agent:
            logs_dir = self.out / "jobs/awl-verify-7-awl/made-up__x/agent"

            @web_filter.filtered
            async def run(self, instruction, environment, context):
                case.did.append(("run", instruction, environment.env))
                if ends:
                    await ends()
                return "done"
        return Agent().run("do it", Environment(), None)

    def test_the_network_is_closed_only_while_the_agent_works(self):
        self.assertEqual(self.trial(), "done")
        closed, (_, said, env), opened = self.did
        self.assertEqual((closed, said, opened), ("close", "do it", "open"))
        self.assertEqual((env["https_proxy"], env["NO_PROXY"].rpartition(",")[2], env["GIT_SSL_CAINFO"]), ("http://10.0.0.8:18091", "10.0.0.9", web_filter.BUNDLE))
        self.assertEqual((self.out / "current").read_text(), "awl-verify-7-awl")
        file = self.out / "awl-verify-7-awl.jsonl"
        self.assertEqual(web_filter.refused(file), 0)
        with open(file, "a") as f:
            f.write('{"why": "list"}\n' * 2)
        self.assertEqual(web_filter.refused(file), 2)
        self.assertIsNone(web_filter.refused(self.out / "awl-verify-8-awl.jsonl"))

    def test_it_opens_again_after_a_timeout(self):
        async def ends():
            raise asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            self.trial(ends)
        self.assertEqual(self.did[-1], "open")

    def test_no_agent_without_a_filter_and_no_grader_without_a_network(self):
        self.fails = "close"
        with self.assertRaisesRegex(web_filter.Problem, "close"):
            self.trial()
        self.assertEqual(self.did, ["close", "open"])
        self.fails = "open"
        with self.assertRaisesRegex(web_filter.Problem, "open"):
            self.trial()
        self.fails, self.on, self.did = None, False, []
        with self.assertRaisesRegex(web_filter.Problem, "gone"):
            self.trial()
        self.assertEqual(self.did, ["close", "open"])

        async def ends():
            self.on = False
        self.on = True
        with self.assertRaisesRegex(web_filter.Problem, "gone"):
            self.trial(ends)

    def test_without_a_filter_nothing_changes(self):
        with mock.patch.dict(os.environ):
            del os.environ["HLAB_WEB"]
            self.assertEqual(self.trial(), "done")
            asyncio.run(web_filter.trusted(None, None))
        self.assertEqual(self.did, [("run", "do it", None)])

    def test_the_firewall_names_the_filter_and_the_model_alone(self):
        mock.patch.stopall()
        with mock.patch.dict(os.environ, HLAB_WEB="http://10.0.0.8:18091", HLAB_PROXY="http://10.0.0.9:18090"), \
                mock.patch.object(subprocess, "run", return_value=types.SimpleNamespace(returncode=0)) as run:
            web_filter.firewall("c", True)
            web_filter.firewall("c", False)
        closed, opened = (c.kwargs["input"] for c in run.call_args_list)
        self.assertEqual([x for x in closed.splitlines() if x.endswith("accept") and "ip daddr" in x], ["ip daddr 10.0.0.8 tcp dport 18091 accept", "ip daddr 10.0.0.9 tcp dport 18090 accept"])
        self.assertIn("\nreject\n", closed)
        self.assertNotIn("reject\n", opened)  # the grader's network is open, and an agent that was left running has no model
        self.assertEqual([x for x in opened.splitlines() if "reject" in x], ["ip daddr 10.0.0.9 tcp dport 18090 reject with tcp reset"])

    def test_a_cancel_while_it_closes_does_not_leave_it_closed(self):
        begun, slow = threading.Event(), threading.Event()

        def firewall(container, closed):
            if closed:
                begun.set()
                slow.wait(5)
            self.did.append("close" if closed else "open")

        async def cancelled():
            task = asyncio.ensure_future(self.behind())
            await asyncio.to_thread(begun.wait, 5)
            task.cancel()
            asyncio.get_running_loop().call_later(0.1, slow.set)
            with self.assertRaises(asyncio.CancelledError):
                await task
        with mock.patch.object(web_filter, "firewall", firewall):
            asyncio.run(cancelled())
        self.assertEqual(self.did, ["close", "open"])
