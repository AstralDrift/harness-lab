"""scripts/ready.py and what the runners say when something is missing. Docker, Harbor, the gateway and awl are made up; git, Bash and the
rest are real. Everything runs in bubblewrap with process numbers and a /run of its own, so that nothing of this machine is seen."""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import types
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import TestCase, mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import ab
import ready

DOCKER = '''#!{python}
import json, pathlib, sys
home, args = pathlib.Path(__file__).resolve().parents[1], sys.argv[1:]
d, said = json.loads((home / "state.json").read_text()), " ".join(args)
with open(home / "docker.log", "a") as f:
    f.write(said + "\\\\n")
def end(text="", code=0):
    print(text, file=sys.stderr if code else sys.stdout)
    sys.exit(code)
if d["compose"] and args[0] == "compose":
    end(d["compose"], 1)
if d["down"] and args[0] != "compose":
    end(d["down"], 1)
if args[0] == "ps":
    end("\\\\n".join(d["names"]))
if args[0] == "port":
    end(f"{{d['port']}}/tcp -> 127.0.0.1:{{d['port']}}")
if args[0] == "logs":
    end("n_slots = 1, n_ctx_slot = " + d["window"])
if args[0] == "run":
    end(d["run"], 1) if d["run"] else end(json.dumps(dict(data=[dict(id="muse-glimmer-1.5", max_model_len=d["told"])])))
if args[0] == "inspect":
    if args[1] not in d["names"]:
        end("Error: No such object: " + args[1], 1)
    if ".Args" in said:
        end(d["args"] if args[1] == "hlab-proxy" else d["engine"])
    if "index" in said:
        end(d["nets"]["ai-net"])
    if "IPAddress" in said:
        end("ai-net=127.0.0.1\\n" if args[1] == "ai-engine" else "ai-net=172.30.0.6\\n" if args[1] == "hlab-proxy-record" else "".join(f"{{k}}={{v}}\\\\n" for k, v in d["nets"].items()))
    end("ai-net")
'''.replace("\\\\n", "\\n")
HARBOR = '''#!{python}
import json, pathlib, sys
home = pathlib.Path(__file__).resolve().parents[1]
if sys.argv[1:] == ["--version"]:
    print(json.loads((home / "state.json").read_text())["harbor"])
else:
    (home / "harbor.log").write_text(" ".join(sys.argv[1:]))
'''
DOWN = "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?"
DENIED = "permission denied while trying to connect to the docker API at unix:///var/run/docker.sock"
UP = "scripts/proxy-up.sh xhigh local.env"


class Gateway(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.asked.append(self.path)
        self.send_response(self.server.status if self.headers["Authorization"] == "Bearer the-key" else 401)
        self.end_headers()
        if self.path == "/metrics":
            return self.wfile.write(self.server.metrics.encode())
        self.wfile.write(json.dumps(dict(data=[dict(id=self.server.model)])).encode())

    def do_POST(self):
        self.server.asked.append("POST " + self.path)
        self.send_error(500)

    def log_message(self, *args):
        pass


class Machine(TestCase):
    """A machine on which everything is there."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.lab, self.awl, self.home = self.tmp / "lab", self.tmp / "awl", self.tmp / "home"
        for d in ("scripts", "tasks", "compose"):
            shutil.copytree(ROOT / d, self.lab / d, ignore=shutil.ignore_patterns("__pycache__"))
        self.data = self.lab / "cache/terminal-bench-2-1"
        for t in [x for x in "\n".join((ROOT / f"tasks/{n}.txt").read_text() for n in ("smoke", "focus4")).splitlines() if x and x[0] != "#"]:
            self.write(self.data / "tasks" / t / "task.toml", "")
        pin = self.commit(self.data)
        for name in ("ab.py", "light.sh"):  # the made-up dataset cannot have the real commit
            file = self.lab / "scripts" / name
            self.assertIn(ab.DATASET, file.read_text())
            file.write_text(file.read_text().replace(ab.DATASET, pin))
        self.write(self.awl / "arena/proxy.py", "")
        self.write(self.awl / "arena/harbor/awl_agent.py", "class Awl:\n    def name():\n        pass\n")
        self.sha = self.commit(self.awl)[:7]
        self.binary = self.write(self.lab / f"cache/awl-{self.sha}", f"#!/bin/sh\necho 'awl 9.9 ({self.sha})'\n", 0o755)
        self.key = self.write(self.home / ".local/state/omarchy/local-ai/gateway.key", "the-key\n")
        self.server = HTTPServer(("127.0.0.1", 0), Gateway)
        self.server.metrics = "# TYPE llamacpp:requests_processing gauge\nllamacpp:requests_processing 0\nllamacpp:requests_deferred 0\n"
        self.server.asked, self.server.status, self.server.model = [], 200, "muse-glimmer-1.5"
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        port = self.server.server_port
        self.args = f"-u /proxy.py --upstream http://ai-gateway:{port} --out /out --port 18090 --host 0.0.0.0 --key-file /key --model muse-glimmer-1.5 --ctx 262144 --reasoning xhigh"
        self.state = dict(down="", compose="", names=["ai-gateway", "ai-engine", "hlab-proxy"], port=port, window="262144", args=self.args, engine=f"--metrics --port {port} -ctk f16 -ctv f16 --api-key the-key",
                          nets={"ai-net": "172.30.0.5"}, run="", told=262144, harbor=ab.HARBOR)
        self.env = self.write(self.lab / "local.env", "# made by proxy-up.sh\nHLAB_PROXY=http://172.30.0.5:18090\nHLAB_PROXY_IP=172.30.0.5\nHLAB_MODEL=muse-glimmer-1.5\n"
                                                      "HLAB_CTX=262144\nHLAB_EFFORT=xhigh\nOPENAI_API_KEY=local\n")
        self.net = self.write(self.lab / "cache/gateway-net.yaml", (ROOT / "compose/gateway-net.yaml.in").read_text().replace("@NET@", "ai-net"))
        for name, text in (("docker", DOCKER), ("harbor", HARBOR)):
            self.write(self.tmp / "bin" / name, text.format(python=sys.executable), 0o755)

    def write(self, file, text, mode=0o644):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
        file.chmod(mode)
        return file

    def commit(self, folder):
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@localhost", "-c", "commit.gpgsign=false", "-C", str(folder)]
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "x", "--allow-empty"]):
            subprocess.run([*git, *args], check=True)
        return subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()

    def bash(self, command, *box, **env):
        """(exit status, stdout, stderr) of a command in the lab's folder."""
        self.write(self.tmp / "state.json", json.dumps(self.state))
        keep = {k: v for k, v in os.environ.items() if not k.startswith(("HLAB_", "AWL_", "OPENAI_", "DOCKER_"))}
        env = {**keep, "PATH": f"{self.tmp}/bin:{os.environ['PATH']}", "HOME": str(self.home), "LOGNAME": "no-such-user", "AWL_REPO": str(self.awl), "HLAB_SHA": self.sha, **env}
        p = subprocess.run(["bwrap", "--dev-bind", "/", "/", "--unshare-pid", "--proc", "/proc", "--tmpfs", "/run", *box, "--chdir", str(self.lab), "bash", "-c", command],
                           env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        self.assertNotIn("the-key", p.stdout + p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        return p.returncode, p.stdout, p.stderr

    def without(self, program):
        """A PATH on which this program is not, also where the machine has it."""
        (self.tmp / "bin" / program).unlink()
        links = self.tmp / "links"
        for folder in reversed(os.environ["PATH"].split(":")):
            for file in Path(folder).glob("*") if folder else ():
                if file.name != program:
                    links.mkdir(exist_ok=True)
                    (links / file.name).unlink(missing_ok=True)
                    (links / file.name).symlink_to(file)
        return f"{self.tmp}/bin:{links}"


# what is broken, the words that say so, and the command that fixes it
def state(**what):
    return lambda m: m.state.update(what)


def gone(*names):
    return lambda m: m.state.update(names=[n for n in m.state["names"] if n not in names])


BROKEN = {
    "the daemon is down": (state(down=DOWN), "The Docker daemon does not answer: " + DOWN, "sudo systemctl start docker"),
    "the user may not": (state(down=DENIED), "This user may not use Docker: " + DENIED, "sudo usermod -aG docker"),
    "no Compose": (state(compose="docker: 'compose' is not a docker command."), "Docker Compose is missing", "docker-compose"),
    "another Harbor": (state(harbor="0.23.1"), "Harbor is 0.23.1, and the lab is pinned to 0.24.0", "uv tool install --force harbor==0.24.0"),
    "no gateway": (gone("ai-gateway"), "The Local AI gateway does not run", "prompts/01-serve.md"),
    "no engine": (gone("ai-engine"), "its engine ai-engine does not", "prompts/01-serve.md"),
    "no key": (lambda m: m.key.unlink(), "The gateway's key cannot be read", "prompts/01-serve.md"),
    "a model still loading": (lambda m: setattr(m.server, "status", 503), "The gateway answers with status 503", "wait until it is ready"),
    "another model": (lambda m: setattr(m.server, "model", "other"), "The gateway serves other", "prompts/01-serve.md"),
    "another cache": (state(engine="--cache-type-k=f16 --cache-type-v=q4_1"), "requires f16 for both KV caches", "prompts/01-serve.md"),
    "another window": (state(window="32768"), "The engine loaded a window of 32768 tokens, and this run needs 262144", "prompts/01-serve.md"),
    "no proxy": (gone("hlab-proxy"), "The proxy hlab-proxy does not run", UP),
    "another effort": (lambda m: m.state.update(args=m.args.replace("xhigh", "low")), "The proxy runs with other settings", UP),
    "another gateway": (lambda m: m.state.update(args=m.args.replace("ai-gateway", "old-gateway")), "It lacks: --upstream http://ai-gateway:", UP),
    "another network": (state(nets={"old-net": "172.30.0.5"}), "The proxy is not on the gateway's network ai-net", "scripts/proxy-up.sh --down && " + UP),
    "no local.env": (lambda m: m.env.unlink(), "local.env is not there", UP),
    "an empty local.env": (lambda m: m.env.write_text(""), "HLAB_PROXY_IP is missing", UP),
    "a stale address": (state(nets={"ai-net": "172.30.0.9"}), "HLAB_PROXY_IP is 172.30.0.5, now 172.30.0.9", UP),
    "a stale overlay": (lambda m: m.net.write_text(m.net.read_text().replace("ai-net", "old-net")), "cache/gateway-net.yaml, which puts the tasks on a network, does not name ai-net", UP),
    "no way to the proxy": (state(run="wget: download timed out"), "A container on ai-net does not reach the proxy: wget: download timed out", "docker logs hlab-proxy"),
    "no network": (state(run="docker: Error response from daemon: network ai-net not found\n\nRun 'docker run --help' for more information"), "does not reach the proxy: docker: Error response from daemon: network ai-net not found", UP),
    "no image": (state(run="docker: Error response from daemon: No such image: python:3.13-alpine\n\nRun 'docker run --help' for more information"), "The image python:3.13-alpine is not installed", "docker pull python:3.13-alpine"),
    "another answer": (state(told=1048576), "The proxy tells a container of [('muse-glimmer-1.5', 1048576)]", UP),
    "no dataset": (lambda m: shutil.rmtree(m.data), "The dataset cache/terminal-bench-2-1 is not there", "git clone https://github.com/harbor-framework/terminal-bench-2-1.git cache/terminal-bench-2-1"),
    "another commit": (lambda m: m.commit(m.data), "not at the pinned", "git -C cache/terminal-bench-2-1 checkout"),
    "a changed dataset": (lambda m: m.write(m.data / "new", "x"), "has local changes: ?? new", "git -C cache/terminal-bench-2-1 stash -u"),
    "no awl": (lambda m: shutil.rmtree(m.awl), "There is no awl checkout at", "git clone https://github.com/AstralDrift/awl"),
    "an engine at work": (lambda m: setattr(m.server, "metrics", "llamacpp:requests_processing 1\nllamacpp:requests_deferred 1\n"), "The model is answering now: 2 requests in progress or waiting", "wait until that program has finished"),
    "another adapter": (lambda m: m.write(m.awl / "arena/harbor/awl_agent.py", "x = 1\n"), "is not the one of", "worktree add --detach"),
    "no awl binary": (lambda m: m.binary.unlink(), "is not built", "zig build -Doptimize=ReleaseSmall"),
    "another awl binary": (lambda m: m.write(m.binary, "#!/bin/sh\necho 'awl 9.9 (0000000)'\n", 0o755), "it says awl 9.9 (0000000)", "zig build -Doptimize=ReleaseSmall"),
}


class Missing(Machine):
    """One test for each line of BROKEN, by ready.py and by light.sh."""

    def missing(self, name):
        breaks, words, fix = BROKEN[name]
        breaks(self)
        code, out, err = self.bash("scripts/ready.py")
        self.assertEqual((code, err), (1, ""), out)
        line = next((x for x in out.split("WRONG  ")[1:] if words in x), "")
        self.assertIn(fix, line, out)
        self.assertIn("  fix: ", line)
        self.assertNotIn("A run can start", out)
        code, out, err = self.bash("scripts/light.sh awl t1 run")
        self.assertEqual((code, out), (1, ""), err)
        self.assertIn(line.split("\n")[0], err)
        self.assertFalse((self.tmp / "harbor.log").exists())


for _name in BROKEN:
    setattr(Missing, "test_" + re.sub(r"\W+", "_", _name), lambda self, name=_name: self.missing(name))


class Check(Machine):
    def test_everything_is_there(self):
        code, out, err = self.bash("scripts/ready.py")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(len(re.findall("^ok ", out, re.M)), 10, out)
        self.assertNotIn("WRONG", out)
        self.assertNotIn("not checked", out)
        self.assertEqual(set(self.server.asked), {"/v1/models", "/metrics"})  # and no completion
        ran = (self.tmp / "docker.log").read_text().splitlines()
        self.assertEqual({x.split()[0] for x in ran}, {"version", "compose", "ps", "port", "inspect", "logs", "run"})
        self.assertEqual([x.split(" python:")[0] for x in ran if x.startswith("run")], ["run --rm --pull never --network ai-net"])
        self.assertFalse((self.tmp / "harbor.log").exists())
        self.assertEqual(self.bash("scripts/ready.py --quiet"), (0, "", ""))

    def test_what_needs_docker_is_not_blamed(self):
        self.state["down"] = DOWN
        out = self.bash("scripts/ready.py")[1]
        self.assertEqual(out.count("WRONG"), 1, out)
        self.assertEqual(out.count("not checked"), 2)
        self.assertIn("If awl ran this command, its sandbox hides Docker", out)

    def test_programs_that_are_not_installed(self):
        for name, words in (("docker", "Docker is not installed"), ("harbor", "Harbor is not on PATH")):
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                code, out, _ = self.bash("scripts/ready.py", PATH=self.without(name))
                self.assertEqual(code, 1)
                self.assertIn(words, out)

    def test_the_other_commit_is_named(self):
        """What is checked out may be somebody's unmerged branch, and measuring that must be a choice."""
        git = ["git", "-C", str(self.awl)]
        subprocess.run([*git, "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
        subprocess.run([*git, "checkout", "-q", "-b", "side"], check=True)
        out = self.bash("scripts/ready.py awl", HLAB_SHA="b0041d3")[1]
        self.assertIn(f"export HLAB_SHA={self.sha}     # or measure what is checked out there: side, part of origin/main. b0041d3 is awl 0.3.0, the old W1 baseline", out)
        self.write(self.awl / "new", "x")
        new = self.commit(self.awl)[:7]
        out = self.bash("scripts/ready.py awl", HLAB_SHA="0000000")[1]
        self.assertIn(f"export HLAB_SHA={new}     # or measure what is checked out there: side, NOT part of origin/main", out)
        self.assertNotIn("baseline", out)

    def test_local_env_may_name_the_recording_relay(self):
        self.env.write_text(self.env.read_text().replace("172.30.0.5", "172.30.0.6"))
        code, out, _ = self.bash("scripts/ready.py")
        self.assertEqual(code, 1)  # without a relay it is a stale address
        self.assertIn("HLAB_PROXY_IP is 172.30.0.6, now 172.30.0.5", out)
        self.state["names"].append("hlab-proxy-record")
        code, out, _ = self.bash("scripts/ready.py")
        self.assertEqual(code, 0, out)
        self.assertIn("local.env names the recording relay in front of that proxy", out)
        self.assertIn("http://172.30.0.6:18090/run/reach/v1/models", (self.tmp / "docker.log").read_text())
        self.assertEqual(self.bash("scripts/light.sh pi t1")[0], 0)

    def test_a_login_older_than_the_group(self):
        r, out = ready.Ready(), io.StringIO()
        with mock.patch.object(ready, "say", return_value=(1, "", DENIED)), mock.patch.object(ready.shutil, "which", return_value="/bin/docker"), \
                mock.patch.object(ready.getpass, "getuser", return_value="me"), mock.patch.object(ready.grp, "getgrnam", return_value=types.SimpleNamespace(gr_mem=["me"])), contextlib.redirect_stdout(out):
            self.assertFalse(r.docker())
        self.assertIn("newgrp docker", out.getvalue())

    def test_the_slot(self):
        alive = f"'{sys.executable}' -c 'import time; time.sleep(60)' harbor run & trap 'kill $!' EXIT; "
        code, out, _ = self.bash(alive + "scripts/ready.py slot")
        self.assertEqual(code, 1)
        self.assertIn("A Harbor run is using the model", out)
        self.write(self.lab / "jobs/wide10.lock", "")
        held = "exec 9>jobs/wide10.lock; flock -n 9; "
        code, out, _ = self.bash(held + "scripts/ready.py slot")
        self.assertEqual(code, 1)
        self.assertIn("Another batch of this lab owns the model slot", out)
        self.assertEqual(self.bash(held + "scripts/ready.py slot", HLAB_SLOT="held")[0], 0)
        code, out, _ = self.bash("scripts/ready.py slot")
        self.assertEqual(code, 0)
        self.assertIn("it answers no request at this moment", out)
        for metrics in ("", "llamacpp:requests_processing_total 3\n"):  # an engine that does not tell is not called free
            self.server.metrics = metrics
            code, out, _ = self.bash("scripts/ready.py slot")
            self.assertEqual(code, 0)
            self.assertIn("whether anything else does could not be asked", out)
        self.server.metrics = "llamacpp:requests_processing 1\n"  # what is left of the batch's last job
        self.assertEqual(self.bash("scripts/ready.py slot", HLAB_SLOT="held")[0], 0)
        self.state["names"].remove("hlab-proxy")  # its replacement would cut a run off
        self.assertIn("scripts/proxy-up.sh xhigh", self.bash(alive + "scripts/ready.py proxy")[1])
        self.state.update(names=["ai-gateway", "ai-engine", "hlab-proxy"], nets={})
        self.assertIn("wait until the Harbor run that is alive now has ended", self.bash(alive + "scripts/ready.py proxy")[1])

    def test_for_the_public_boards_setup(self):
        """It starts a proxy of its own and gets the binary as an argument, so neither is asked for."""
        self.state.update(names=["ai-gateway", "ai-engine"], window="262144", engine="--temp=1.0 --top-p 0.95 --top-k 64 -m /models/UD-Q4_K_XL.gguf")
        self.env.unlink()
        self.binary.unlink()
        code, out, _ = self.bash("scripts/ready.py --local-llm")
        self.assertEqual(code, 0, out)
        self.assertIn("A Terminal-Bench run can start", out)
        self.assertIn("sample, deepswe and check were not looked at", out)
        self.state["engine"] = "-m other.gguf"
        code, out, _ = self.bash("scripts/ready.py --local-llm")
        self.assertEqual(code, 1)
        self.assertIn('lack "UD-Q4_K_XL"', out)


class Sandbox(Machine):
    HIDDEN = ("--ro-bind", "/dev/null", "/run/docker.sock")  # as awl's sandbox does

    def test_it_is_said_first_and_alone(self):
        self.state["down"] = DOWN
        for command in ("scripts/ready.py", "scripts/light.sh awl t1", "scripts/light.sh pi t1 run", "scripts/wide10.sh t1", "scripts/focus.sh t1 run", "scripts/proxy-up.sh xhigh"):
            code, out, err = self.bash(command, *self.HIDDEN)
            said = out if command == "scripts/ready.py" else err
            self.assertNotEqual(code, 0, command)
            self.assertTrue(said.startswith("WRONG  This command runs in awl's sandbox, which hides Docker and the network"), said)
            self.assertIn("in your own terminal, or at awl's prompt with a leading !", said)
            self.assertEqual(said.count("WRONG"), 1)
            self.assertNotIn("AWL_SANDBOX", said)
            self.assertNotIn("systemctl", said)

    def test_docker_with_its_socket_elsewhere(self):
        first, net = b"/usr/bin/sleep\0infinity\0", "Inter-|\n face |\n    lo: 0 0\n"
        with mock.patch.object(ready.os, "stat", side_effect=FileNotFoundError), mock.patch.object(ready.Path, "read_bytes", return_value=first), mock.patch.object(ready.Path, "read_text", return_value=net):
            self.assertTrue(ready.sandboxed())
            with mock.patch.object(ready.Path, "read_text", return_value=net + "  eth0: 0 0\n"):
                self.assertFalse(ready.sandboxed())


class Runners(Machine):
    def test_light_runs_when_all_is_there(self):
        for agent in ("awl", "pi"):
            code, _, err = self.bash(f"scripts/light.sh {agent} t1")
            self.assertEqual(code, 0, err)
            self.assertIn("--print-config", (self.tmp / "harbor.log").read_text())
        self.binary.unlink()  # which only a run of awl needs
        shutil.rmtree(self.awl)  # as is the checkout, once the proxy runs
        code, _, err = self.bash("scripts/light.sh pi t1")
        self.assertEqual(code, 0, err)

    def test_lights_own_checks_hold_and_speak(self):
        """Also if ready.py had missed it."""
        for name, words in {"another Harbor": "Harbor is not 0.24.0", "no Compose": "Docker Compose does not run", "no proxy": "the proxy hlab-proxy does not run with the settings",
                            "another effort": "the proxy hlab-proxy does not run with the settings", "another answer": "did not get the right model list", "no way to the proxy": "did not get the right model list",
                            "another commit": "is not at", "a changed dataset": "has local changes", "another adapter": "is not the one of", "another awl binary": "is not a build of"}.items():
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                BROKEN[name][0](self)
                self.write(self.lab / "scripts/ready.py", "")
                p = self.bash_with_traceback("scripts/light.sh awl t1 run")
                self.assertEqual(p[0], 1)
                self.assertIn("light: ", p[1])
                self.assertIn(words, p[1])
                self.assertFalse((self.tmp / "harbor.log").exists())
        for change, words in (("HLAB_EFFORT=low", "local.env names muse-glimmer-1.5, window 262144, effort low"), ("HLAB_PROXY_IP=1.2.3.4", "do not fit together")):
            self.doCleanups()
            self.setUp()
            self.write(self.lab / "scripts/ready.py", "")
            self.env.write_text(self.env.read_text() + change + "\n")
            code, _, err = self.bash("scripts/light.sh awl t1 run")
            self.assertEqual(code, 1)
            self.assertIn(words, err)

    def bash_with_traceback(self, command):
        """light.sh reads the proxy's answer in Python, which complains in its own way before light.sh does."""
        with mock.patch.object(self, "assertNotIn"):
            code, _, err = self.bash(command)
        return code, err

    def test_wrong_arguments(self):
        for command, code, words in (("light.sh awl a/b", 1, 'the suffix "a/b"'), ("light.sh awl t1 go", 2, 'not "go"'), ("light.sh other t1", 2, 'No harness "other"'),
                                     ("wide10.sh a/b", 1, 'the suffix "a/b"'), ("wide10.sh t1 pi", 1, 'not "pi"'), ("focus.sh t1 go", 1, "usage: scripts/focus.sh")):
            got, _, err = self.bash("scripts/" + command)
            self.assertEqual(got, code, command)
            self.assertIn(words, err)
        for script in ("light.sh awl t1", "wide10.sh t1"):
            code, _, err = self.bash("scripts/" + script, HLAB_STAGE="other")
            self.assertNotEqual(code, 0)
            self.assertIn('HLAB_STAGE is "other"', err)

    def test_batches(self):
        for command in ("scripts/wide10.sh t1 awl", "scripts/focus.sh t1 run"):
            self.state["down"] = DOWN
            code, _, err = self.bash(command)
            self.assertEqual(code, 1)
            self.assertIn("The Docker daemon does not answer", err)
            self.state["down"], self.server.metrics = "", "llamacpp:requests_processing 1\n"
            code, _, err = self.bash(command)
            self.assertEqual(code, 1)
            self.assertIn("The model is answering now: 1 request in progress", err)
            self.assertNotIn("Another batch", err)
            self.assertEqual(list((self.lab / "scorecard/filled").glob("*")), [])  # the suffix is still free
            code, _, err = self.bash("exec 9>jobs/wide10.lock; flock -n 9; " + command + " 9>&-")
            self.assertEqual(code, 1)
            self.assertRegex(err, "(?i)another batch owns the model slot")
        self.write(self.awl / "new", "x")
        code, _, err = self.bash("scripts/focus.sh t1")
        self.assertEqual(code, 1)
        self.assertIn("has changes that are not committed", err)

    def test_proxy_up_does_not_write_its_complaint_into_local_env(self):
        for breaks, words in ((state(down=DOWN), "The Docker daemon does not answer"), (gone("ai-gateway"), "no Local AI gateway container is running"),
                              (lambda m: m.key.unlink(), "no gateway key"), (lambda m: shutil.rmtree(m.awl), "set AWL_REPO")):
            self.doCleanups()
            self.setUp()
            breaks(self)
            code, out, err = self.bash("scripts/proxy-up.sh xhigh")
            self.assertEqual((code, out), (2, ""), err)
            self.assertIn(words, err)
            before = self.env.read_text()
            code, _, err = self.bash("scripts/proxy-up.sh xhigh local.env")
            self.assertEqual(code, 2)
            self.assertIn(words, err)
            self.assertEqual((self.env.read_text(), list(self.lab.glob("local.env.*"))), (before, []))

    def test_proxy_up_renews_local_env(self):
        curl = "#!/bin/sh\necho '{\"data\": [{\"id\": \"muse-glimmer-1.5\"}]}'\n"
        self.write(self.tmp / "bin/curl", curl, 0o755)
        want = self.env.read_text().split("\n", 1)[1]
        self.env.write_text("old\n")
        code, out, err = self.bash("scripts/proxy-up.sh xhigh local.env")
        self.assertEqual((code, out), (0, ""), err)
        self.assertEqual(self.env.read_text().split("\n", 1)[1], want)
        self.assertEqual(self.bash("scripts/ready.py")[0], 0)

    def test_the_pins_are_those_of_light(self):
        text = (ROOT / "scripts/light.sh").read_text()
        for pin in (ready.TB[2], ready.SWE[2], ready.MODEL, str(ready.WINDOW), f"HLAB_SHA:-{ready.SHA}", f"HLAB_EFFORT == {ready.EFFORT}", ready.IMAGE):
            self.assertIn(pin, text)
