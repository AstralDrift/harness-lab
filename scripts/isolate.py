#!/usr/bin/env python3
"""Bubblewrap boxes for climb.py, and the one way out of the worker's box: a relay to the model endpoint.

worker():     the local model in awl. No network but the relay, no home folder, read-only evidence, one writable source tree.
build():      a candidate's build and tests, which run code the model wrote. No network, one writable source tree.
supervisor(): the user's own hosted agent. It keeps its home folder, sign-in and network, because it cannot work without them.
              This lab, the dataset, the jobs and the awl checkouts are replaced by empty folders.

As a program (inside the worker's box only):  isolate.py inner SOCKET PORT -- COMMAND...
It carries 127.0.0.1:PORT to the relay's Unix socket and runs COMMAND.
"""
import ctypes
import http.client
import os
import platform
import resource
import shutil
import signal
import socket
import socketserver
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit

PORT = 8080
MAX_BODY = 64 << 20
ROUTES = {("GET", "/v1/models"), ("POST", "/v1/chat/completions")}


def harden():
    """Once per climb.py process: no core dumps, and a new session keyring, so that no child sees the login's keys."""
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    number = {"x86_64": 250, "aarch64": 219}.get(platform.machine())
    if number:
        ctypes.CDLL(None).syscall(number, 1, None, 0, 0, 0)  # keyctl(KEYCTL_JOIN_SESSION_KEYRING, NULL)


def make_etc(folder):
    """The /etc of a box: made up, except the library cache."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "hostname").write_text("climb\n")
    (folder / "hosts").write_text("127.0.0.1 localhost\n")
    (folder / "passwd").write_text(f"climb:x:{os.getuid()}:{os.getgid()}::/home/climb:/bin/sh\n")
    if Path("/etc/ld.so.cache").exists():
        shutil.copyfile("/etc/ld.so.cache", folder / "ld.so.cache")
    return folder


def _box(etc, env):
    argv = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--cap-drop", "ALL", "--clearenv", "--ro-bind", "/usr", "/usr"]
    for name in ("bin", "sbin", "lib", "lib64"):
        path = Path("/") / name
        if path.is_symlink():
            argv += ["--symlink", os.readlink(path), str(path)]
        elif path.is_dir():
            argv += ["--ro-bind", str(path), str(path)]
    argv += ["--proc", "/proc", "--dev", "/dev", "--size", str(2 << 30), "--tmpfs", "/tmp", "--dir", "/home/climb",
             "--ro-bind", str(etc), "/etc"]
    for k, v in {"HOME": "/home/climb", "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", **env}.items():
        argv += ["--setenv", k, v]
    return argv


def mounts(tools):
    """(PATH, bwrap options) for `tools`: {name: (folder, path of its program's folder inside it)}, or (one program file, ".")."""
    path = ":".join([*(f"/opt/{n}/{sub}".rstrip("/.") for n, (_, sub) in tools.items()), "/usr/bin", "/bin"])
    return path, [x for name, (folder, _) in tools.items() for x in ("--ro-bind", str(folder), f"/opt/{name}/{name}" if Path(folder).is_file() else f"/opt/{name}")]


def worker(command, *, etc, tree, evidence, state, relay_dir, binary, env, tools=None):
    """`command` runs in /work/awl. It can write there, in /state (its own session files) and in a private /tmp."""
    path, programs = mounts(tools or {})
    return [*_box(etc, {**env, "PATH": path}), *programs, "--unshare-user", "--disable-userns", "--bind", str(tree), "/work/awl", "--ro-bind", str(evidence), "/work/evidence",
            "--bind", str(state), "/state", "--ro-bind", str(relay_dir), "/relay", "--ro-bind", str(binary), "/opt/awl",
            "--ro-bind", str(Path(__file__).resolve()), "/opt/isolate.py", "--chdir", "/work/awl", "--",
            "/usr/bin/python3", "-I", "/opt/isolate.py", "inner", "/relay/sock", str(PORT), "--", *command]


def build(command, *, etc, tree, tools, env, git="--ro-bind"):
    """`tools`: as for mounts(). Nested sandboxes stay possible: awl's own check uses one."""
    path, programs = mounts(tools)
    return [*_box(etc, {**env, "PATH": path}), *programs, "--bind", str(tree), "/work/awl", git, str(tree / ".git"), "/work/awl/.git", "--chdir", "/work/awl", "--", *command]


def supervisor(command, *, view, at, hide):
    """The supervisor's own tool, with its sign-in and network, but without the folders in `hide`, the visible folders of the home
    directory and saved agent sessions. `at`: where `view` appears, a path inside one of the hidden folders."""
    home = Path.home()
    hide = [*hide, *(p for p in home.iterdir() if not p.name.startswith(".") and p.is_dir()), home / ".claude/projects", home / ".codex/sessions"]
    program = Path(shutil.which(command[0]) or command[0]).resolve()
    argv = ["bwrap", "--dev-bind", "/", "/", "--die-with-parent"]
    hide = sorted({Path(h).resolve() for h in hide if Path(h).is_dir()})
    for h in hide:
        if not any(o in h.parents for o in hide):
            argv += ["--tmpfs", str(h)]
    for sock in {Path(p).resolve() for p in ("/run/docker.sock", "/var/run/docker.sock") if Path(p).exists()}:
        argv += ["--ro-bind", "/dev/null", str(sock)]  # Docker can read any file for whoever may ask it
    if program.is_file() and any(h in program.parents for h in hide):
        argv += ["--ro-bind", str(program), str(program)]
    return [*argv, "--ro-bind", str(view), str(at), "--chdir", str(at), "--", *command]


def run(argv, *, timeout, out, err, stdin=None, env=None, cwd=None, poll=None, every=2):
    """(exit code or None, why it was stopped or None). `poll` may return a reason to stop the command early."""
    with open(out, "wb") as o, open(err, "wb") as e:
        p = subprocess.Popen(argv, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL, stdout=o, stderr=e, env=env,
                             cwd=cwd, start_new_session=True)
        why, end = None, time.monotonic() + timeout
        if stdin is not None:
            threading.Thread(target=_feed, args=(p.stdin, stdin), daemon=True).start()
        try:
            while True:
                left = end - time.monotonic()
                try:
                    return p.wait(max(0.01, min(every, left))), None
                except subprocess.TimeoutExpired:
                    why = "timed out" if time.monotonic() >= end else poll() if poll else None
                    if why:
                        return None, why
        finally:
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()


def _feed(pipe, text):
    try:
        with pipe:
            pipe.write(text.encode())
    except OSError:
        pass  # the program ended without reading it all


class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


class Relay:
    """Listens on DIR/sock and passes two requests to UPSTREAM/run/NAME: the model list and chat completions.
    The caller cannot choose another run name, so it cannot write into another job's request log."""

    def __init__(self, folder, upstream, name):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "sock"
        path.unlink(missing_ok=True)
        up = urlsplit(upstream) if upstream else None
        base = f"{up.path.rstrip('/')}/run/{name}" if up else ""

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def address_string(self):
                return "worker"

            def refuse(self, code, text):
                body = ('{"error":{"message":"%s"}}' % text).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)
                self.close_connection = True

            def do_GET(self):
                self.forward()

            def do_POST(self):
                self.forward()

            def forward(self):
                if (self.command, self.path) not in ROUTES:
                    return self.refuse(403, "only the model list and chat completions are reachable")
                length = self.headers.get("Content-Length") or "0"
                if not length.isdigit() or int(length) > MAX_BODY or self.headers.get("Transfer-Encoding"):
                    return self.refuse(413, "request body refused")
                body = self.rfile.read(int(length))
                if not up:
                    return self.refuse(503, "no model in a dry run")
                conn = http.client.HTTPConnection(up.hostname, up.port or 80, timeout=900)
                try:
                    conn.request(self.command, base + self.path, body=body if self.command == "POST" else None,
                                 headers={"Content-Type": "application/json"})
                    r = conn.getresponse()
                    self.send_response(r.status)
                    self.send_header("Content-Type", r.getheader("Content-Type") or "application/json")
                    self.send_header("Transfer-Encoding", "chunked")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    while chunk := r.read1(65536):
                        self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                        self.wfile.flush()
                    self.wfile.write(b"0\r\n\r\n")
                except OSError:
                    pass  # either side hung up; the reader sees a cut reply
                finally:
                    conn.close()
                    self.close_connection = True

        # A Unix socket path holds about 100 bytes, and a climb's folder can be deeper than that.
        here = os.open(folder, os.O_PATH | os.O_DIRECTORY)
        try:
            self.server = _Server(f"/proc/self/fd/{here}/sock", Handler)
        finally:
            os.close(here)
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.server.shutdown()
        self.server.server_close()


def _pump(a, b):
    try:
        while data := a.recv(65536):
            b.sendall(data)
    except OSError:
        pass
    try:
        b.shutdown(socket.SHUT_WR)
    except OSError:
        pass


def inner(path, port, command):
    listener = socket.create_server(("127.0.0.1", port))

    def serve():
        while True:
            here, _ = listener.accept()
            out = socket.socket(socket.AF_UNIX)
            try:
                out.connect(path)
            except OSError:
                here.close()
                continue
            for pair in ((here, out), (out, here)):
                threading.Thread(target=_pump, args=pair, daemon=True).start()
    threading.Thread(target=serve, daemon=True).start()
    return subprocess.run(command).returncode


if __name__ == "__main__":
    if len(sys.argv) < 6 or sys.argv[1] != "inner" or sys.argv[4] != "--":
        sys.exit(__doc__)
    sys.exit(inner(sys.argv[2], int(sys.argv[3]), sys.argv[5:]))
