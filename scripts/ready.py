#!/usr/bin/env python3
"""Is everything there that a run needs? One line for each need: ok, or what is wrong and the command that fixes it.

  scripts/ready.py               what scripts/light.sh, wide10.sh and focus.sh need, for the stage in HLAB_STAGE and the awl build in HLAB_SHA
  scripts/ready.py --local-llm   what scripts/local-llm.sh needs. It starts a proxy of its own
  scripts/ready.py docker proxy  only these parts (docker, which the others need, harbor, model, proxy, dataset, awl, slot)

Exit 0: a run can start. Exit 1: it cannot. It repairs nothing, starts no server and sends no completion. The one container it runs asks the
proxy for its model list from the gateway's network, as light.sh does, and is gone afterwards. The runners call it with --quiet.
"""
import argparse
import fcntl
import getpass
import grp
import http.client
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import ab
import server

ROOT = Path(__file__).resolve().parents[1]
PARTS = ("docker", "harbor", "model", "proxy", "dataset", "awl", "slot")
MODEL, EFFORT, WINDOW, SHA = "muse-glimmer-1.5", "xhigh", 262144, "b0041d3"  # as light.sh wants them
IMAGE = "python:3.13-alpine"
NETWORKS = '{{range $k, $v := .NetworkSettings.Networks}}{{$k}}={{$v.IPAddress}}{{"\\n"}}{{end}}'
TB = ("terminal-bench-2-1", "https://github.com/harbor-framework/terminal-bench-2-1.git", ab.DATASET)
SWE = ("deep-swe", "https://github.com/datacurve-ai/deep-swe.git", "0b9fabbb63b9104d678fe965e1632f2dd9eaa2ea")
SERVE = "in Local AI, start the recipe and wait until it is ready (prompts/01-serve.md). Do not start its containers by hand"
OWN_WAYS = "run the same command in your own terminal, or at awl's prompt with a leading !"
PROXY_UP = f"scripts/proxy-up.sh {EFFORT} local.env"


def say(*argv, seconds=30, **more):
    """(exit status, what it printed, what it complained). A program that is missing or hangs is a failure with words."""
    try:
        p = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=seconds, **more)
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except subprocess.TimeoutExpired:
        return 124, "", f"{argv[0]} did not answer in {seconds} s"
    except OSError as e:
        return 127, "", f"{argv[0]}: {e.strerror}"


def last(text):
    lines = [x.strip() for x in text.splitlines() if x.strip() and not x.startswith("Run 'docker ")]  # what docker adds to each error
    return (lines or ["it gave no reason"])[-1]


def sandboxed():
    """Does this run as a command in awl's sandbox? It puts /dev/null over Docker's socket. Where Docker has its socket elsewhere, the
    sandbox still shows as a first process `sleep infinity` with no network but its own loopback."""
    for path in ("/run/docker.sock", "/var/run/docker.sock"):
        try:
            if stat.S_ISCHR(os.stat(path).st_mode):
                return True
        except OSError:
            pass
    try:
        first = Path("/proc/1/cmdline").read_bytes().split(b"\0")[:2]
        nets = [x.split(":")[0].strip() for x in Path("/proc/net/dev").read_text().splitlines()[2:]]
    except OSError:
        return False
    return [os.path.basename(first[0]), *first[1:]] == [b"sleep", b"infinity"] and nets == ["lo"]


class Ready:
    def __init__(self, local_llm=False, awl=True, quiet=False):
        self.local_llm, self.build, self.quiet, self.bad = local_llm, awl, quiet, 0
        self.gateway = self.net = self.upstream = None
        self.usable = False  # Docker

    def ok(self, text):
        if not self.quiet:
            print("ok     " + text)

    def wrong(self, text, *fix):
        self.bad += 1
        out = sys.stderr if self.quiet else sys.stdout
        print("WRONG  " + text, file=out)
        for i, line in enumerate(fix):
            print(("  fix: " if not i else "       ") + line, file=out)

    def skip(self, text):
        if not self.quiet:
            print("  --   not checked: " + text)

    def docker(self):
        """True when Docker can be used. The rest that needs it is not looked at otherwise."""
        if not shutil.which("docker"):
            self.wrong("Docker is not installed (no `docker` on PATH)", "sudo pacman -S docker docker-compose" if shutil.which("pacman") else "see https://docs.docker.com/engine/install/")
            return False
        code, _, err = say("docker", "version", "--format", "{{.Server.Version}}")
        if code:
            if "permission denied" in err.lower():
                try:
                    member = getpass.getuser() in grp.getgrnam("docker").gr_mem
                except (KeyError, OSError):
                    member = False
                if member:
                    self.wrong("You are in the group `docker`, but this login is older than that, so Docker refuses it", "newgrp docker     # for this shell; log out and in again for all of them")
                else:
                    self.wrong("This user may not use Docker: " + last(err), 'sudo usermod -aG docker "$USER"     # then log out and in again. Whoever is in this group is as good as root')
            else:
                self.wrong("The Docker daemon does not answer: " + last(err), "sudo systemctl start docker", f"If awl ran this command, its sandbox hides Docker: {OWN_WAYS}")
            return False
        self.usable = True
        self.ok("Docker is installed, its daemon runs and this user may use it")
        code, _, err = say("docker", "compose", "version")
        if code:
            self.wrong("Docker Compose is missing, and Harbor needs it: " + last(err), "sudo pacman -S docker-compose" if shutil.which("pacman") else "sudo apt-get install docker-compose-v2     # docker-compose-plugin with Docker's own packages")
        else:
            self.ok("Docker Compose is there")
        return True

    def harbor(self):
        fix = f"uv tool install --force harbor=={ab.HARBOR}"
        if not shutil.which("harbor"):
            return self.wrong("Harbor is not on PATH", fix, 'export PATH="$HOME/.local/bin:$PATH"     # if it is installed')
        code, got, err = say("harbor", "--version", seconds=60)
        if code or got != ab.HARBOR:
            return self.wrong(f"Harbor is {got or 'without a version (' + last(err) + ')'}, and the lab is pinned to {ab.HARBOR}", fix)
        self.ok(f"Harbor is {ab.HARBOR}")

    def model(self):
        """The gateway and the engine of Local AI. The key is sent to the gateway on this machine only and never printed."""
        before = self.bad
        names = say("docker", "ps", "--format", "{{.Names}}")[1].splitlines()
        self.gateway = next((n for n in names if n.endswith("-gateway")), None)
        if not self.gateway:
            return self.wrong("The Local AI gateway does not run (no container named *-gateway), so there is no model and no network for the proxy", SERVE)
        engine = self.gateway.removesuffix("-gateway") + "-engine"
        if engine not in names:
            return self.wrong(f"The gateway runs, but its engine {engine} does not", SERVE)
        self.net = say("docker", "inspect", self.gateway, "--format", "{{range $k, $v := .NetworkSettings.Networks}}{{$k}}{{end}}")[1]
        port = re.search(r"^(\d+)/tcp", say("docker", "port", self.gateway)[1], re.M)
        key = Path.home() / ".local/state/omarchy/local-ai/gateway.key"
        if not port:
            return self.wrong(f"The gateway {self.gateway} publishes no port", SERVE)
        self.upstream = f"http://{self.gateway}:{port[1]}"
        try:
            ask = urllib.request.Request(f"http://127.0.0.1:{port[1]}/v1/models", headers={"Authorization": "Bearer " + key.read_text().strip()})
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(ask, timeout=10) as r:
                served = json.load(r)["data"][0]["id"]
        except urllib.error.HTTPError as e:
            return self.wrong(f"The gateway answers with status {e.code}" + (": its key is not the one in " + str(key) if e.code in (401, 403) else ""), SERVE)
        except OSError as e:
            if getattr(e, "filename", None):
                return self.wrong(f"The gateway's key cannot be read: {key} ({e.strerror})", SERVE)
            return self.wrong(f"The gateway runs but does not answer on 127.0.0.1:{port[1]} ({e}). A model that is still loading looks like this", SERVE)
        except (ValueError, LookupError, TypeError):
            return self.wrong("The gateway's model list cannot be read", SERVE)
        if served != MODEL:
            self.wrong(f"The gateway serves {served}, and the lab measures {MODEL}", SERVE)
        # an engine whose log no longer goes back to its start names no window: the proxy's own is compared below
        code, out, err = say("docker", "logs", engine, seconds=60)
        window = re.findall(r"n_ctx_slot = (\d+)", out + "\n" + err)
        want = 262144 if self.local_llm else WINDOW
        if window and (int(window[-1]) < want if self.local_llm else int(window[-1]) != want):
            self.wrong(f"The engine loaded a window of {window[-1]} tokens, and this run needs {want}", SERVE)
        if not self.local_llm:
            options = server.parse(say("docker", "inspect", engine, "--format", '{{join .Args " "}}')[1])
            if any(options.get(key) != "f16" for key in ("keys", "values")):
                self.wrong("This run requires f16 for both KV caches. Check -ctk and -ctv", SERVE)
        if self.local_llm and (weights := os.environ.get("WEIGHTS", "UD-Q4_K_XL")):  # as local-llm.sh, which says the rest
            args = say("docker", "inspect", engine, "--format", '{{join .Args " "}} {{range .Mounts}}{{.Source}} {{end}}')[1].replace("=", " ")
            for want in (weights, "--temp 1.0", "--top-p 0.95", "--top-k 64"):
                if want not in args:
                    self.wrong(f'The engine\'s arguments lack "{want}" (README.md, "Against the public local model board")', SERVE)
        if self.bad == before:
            self.ok(f"The gateway and the engine run and serve {MODEL}")

    def proxy(self):
        """The proxy, what local.env says of it, and the way to it from a task's container."""
        if not self.upstream:
            return self.skip("the proxy, local.env and the way to the proxy, which need the gateway")
        name, port = "hlab-proxy", os.environ.get("HLAB_PROXY_PORT") or "18090"
        again = [f"scripts/proxy-up.sh --down && {PROXY_UP}"]
        if ab.other_harbor():
            again.insert(0, "wait until the Harbor run that is alive now has ended: it may use this proxy. Then")
        code, args, _ = say("docker", "inspect", name, "--format", '{{join .Args " "}}')
        if code or name not in say("docker", "ps", "--format", "{{.Names}}")[1].splitlines():
            return self.wrong(f"The proxy {name} does not run. It is gone after a reboot and whenever it was stopped", PROXY_UP)
        want = [f"--upstream {self.upstream}", f"--port {port}", f"--model {MODEL} --ctx {WINDOW} --reasoning {EFFORT}"]
        if lacks := [w for w in want if w + " " not in args + " "]:
            return self.wrong(f"The proxy runs with other settings. It lacks: {', '.join(lacks)}", *again)
        at = lambda container: dict(x.split("=", 1) for x in say("docker", "inspect", container, "--format", NETWORKS)[1].splitlines() if "=" in x).get(self.net)
        address = at(name)
        if not address:
            return self.wrong(f"The proxy is not on the gateway's network {self.net}", *again)
        self.ok(f"The proxy runs on the network {self.net} with the expected settings")

        env, overlay = ROOT / "local.env", ROOT / "cache/gateway-net.yaml"
        have = dict(x.split("=", 1) for x in env.read_text().splitlines() if "=" in x and x[0] != "#") if env.is_file() else None
        relay = at(name + "-record")  # scripts/record-up.sh, which stands in front of the proxy and may be named in its place
        recorded = bool(relay and have and have.get("HLAB_PROXY_IP") == relay)
        address = relay if recorded else address
        want = dict(HLAB_PROXY=f"http://{address}:{port}", HLAB_PROXY_IP=address, HLAB_MODEL=MODEL, HLAB_CTX=str(WINDOW), HLAB_EFFORT=EFFORT, OPENAI_API_KEY="local")
        if have is None:
            self.wrong("local.env is not there", PROXY_UP)
        elif off := [f"{k} is {have[k]}, now {v}" if k in have else f"{k} is missing" for k, v in want.items() if have.get(k) != v]:
            self.wrong(f"local.env does not fit the proxy that runs now, whose address can change with each start: {'; '.join(off)}", PROXY_UP)
        else:
            self.ok("local.env names " + ("the recording relay in front of that proxy" if recorded else "that proxy"))
        if not overlay.is_file() or f"\n    name: {self.net}\n" not in overlay.read_text() + "\n":
            self.wrong(f"cache/gateway-net.yaml, which puts the tasks on a network, does not name {self.net}", PROXY_UP)

        code, out, err = say("docker", "run", "--rm", "--pull", "never", "--network", self.net, IMAGE, "wget", "-qO-", "-T5", want["HLAB_PROXY"] + "/run/reach/v1/models", seconds=60)
        try:
            got = [(m["id"], m["max_model_len"]) for m in json.loads(out)["data"]]
        except (ValueError, LookupError, TypeError):
            got = None
        if code and "no such image" in err.lower():
            self.wrong(f"The image {IMAGE} is not installed", f"docker pull {IMAGE}")
        elif code or got is None:
            self.wrong(f"A container on {self.net} does not reach the proxy: {last(err)}", f"docker logs {name}     # what the proxy says", *again)
        elif got != [(MODEL, WINDOW)]:
            self.wrong(f"The proxy tells a container of {got}, not of {MODEL} with {WINDOW} tokens", *again)
        else:
            self.ok("A container on that network reaches the proxy")

    def dataset(self):
        name, url, pin = SWE if os.environ.get("HLAB_STAGE") == "deepswe-sample" and not self.local_llm else TB
        at = f"cache/{name}"
        if not (ROOT / at / ".git").exists():
            return self.wrong(f"The dataset {at} is not there", f"git clone {url} {at} && git -C {at} checkout {pin}")
        code, got, err = say("git", "-C", str(ROOT / at), "rev-parse", "HEAD")
        if code or got != pin:
            return self.wrong(f"The dataset {at} is at {got[:12] if not code else 'no commit (' + last(err) + ')'}, not at the pinned {pin[:12]}", f"git -C {at} fetch origin && git -C {at} checkout {pin}")
        code, changed, err = say("git", "-C", str(ROOT / at), "status", "--porcelain", seconds=60)
        if code or changed:
            return self.wrong(f"The dataset {at} has local changes: {last(changed or err)}", f"git -C {at} stash -u     # puts them aside, and keeps them")
        self.ok(f"The dataset {at} is at its pinned commit")

    def awl(self):
        repo, sha, before = Path(os.environ.get("AWL_REPO") or Path.home() / "Dev/awl"), os.environ.get("HLAB_SHA") or SHA, self.bad
        at, git = shlex.quote(str(repo)), ["git", "-C", str(repo)]
        if say(*git, "rev-parse", "--git-dir")[0]:
            return self.wrong(f"There is no awl checkout at {repo}", f"git clone https://github.com/AstralDrift/awl {at}", "export AWL_REPO=FOLDER     # if you have one elsewhere")
        if not (repo / "arena/proxy.py").is_file():
            self.wrong(f"{repo} has no arena/proxy.py, which the proxy runs", f"git -C {at} status     # is it on main?")
        if self.build and not self.local_llm:
            self.pinned(repo, sha, at, git)
        if self.bad == before:
            self.ok(f"The awl checkout is there: {repo}" if self.local_llm or not self.build else f"The awl checkout, its adapter and the binary cache/awl-{sha} are there")

    def pinned(self, repo, sha, at, git):
        """The adapter and the binary of one awl commit."""
        if not re.fullmatch(r"[0-9a-f]{7,40}", sha):
            return self.wrong(f"HLAB_SHA is {sha}, not a commit of 7 to 40 hexadecimal digits", f"export HLAB_SHA=$(git -C {at} rev-parse --short HEAD)")
        head, branch = say(*git, "rev-parse", "--short", "HEAD")[1], say(*git, "branch", "--show-current")[1] or "no branch"
        merged = say(*git, "merge-base", "--is-ancestor", "HEAD", "origin/main")[0] == 0
        other = f"export HLAB_SHA={head}     # or measure what is checked out there: {branch}, " + ("part of origin/main" if merged else "NOT part of origin/main, so perhaps unmerged work")
        if sha == SHA:
            other += f". {SHA} is awl 0.3.0, the old W1 baseline, on purpose"
        if say(*git, "cat-file", "-e", sha + "^{commit}")[0]:
            return self.wrong(f"The awl checkout does not know the commit {sha}", f"git -C {at} fetch origin", other)
        if say(*git, "diff", "--quiet", sha, "--", "arena/harbor/awl_agent.py")[0]:
            self.wrong(f"The adapter arena/harbor/awl_agent.py in {repo} is not the one of {sha}, the build to measure",
                       f'git -C {at} worktree add --detach "$PWD/cache/awl-repo-{sha}" {sha} && export AWL_REPO="$PWD/cache/awl-repo-{sha}"', other)
        elif shutil.which("harbor"):
            with open(shutil.which("harbor"), errors="replace") as f:
                python = f.readline()[2:].strip()
            env = {k: v for k, v in os.environ.items() if not k.startswith("AWL_")}
            code, _, err = say(python, "-c", "from arena.harbor.awl_agent import Awl; Awl.name()", seconds=60, env=dict(env, PYTHONPATH=str(repo), PYTHONDONTWRITEBYTECODE="1"))
            if code:
                self.wrong(f"Harbor cannot load awl's adapter: {last(err)}", f"uv tool install --force harbor=={ab.HARBOR}")
        binary, tree = ROOT / f"cache/awl-{sha}", f'"${{TMPDIR:-/tmp}}/awl-pin-{sha}"'
        build = [f"git -C {at} worktree add --detach {tree} {sha}", f"ZIG=$(cd {at} && mise where zig)",
                 f'(cd {tree} && PATH="$ZIG:$PATH" zig build -Doptimize=ReleaseSmall) && mkdir -p cache && cp {tree}/zig-out/bin/awl cache/awl-{sha}', f"git -C {at} worktree remove {tree}"]
        if not binary.is_file():
            return self.wrong(f"The awl binary cache/awl-{sha} is not built", *build)
        code, out, err = say(str(binary), "--version")
        if code or f"({sha})" not in out:
            self.wrong(f"cache/awl-{sha} is not a build of {sha}: it says {out or last(err)}", *build)

    def slot(self):
        before = self.bad
        if ab.other_harbor():
            self.wrong("A Harbor run is using the model. One run at a time", "pgrep -af 'harbor run'     # which one. Wait until it has ended")
        lock = ROOT / "jobs/wide10.lock"
        if not os.environ.get("HLAB_SLOT") and lock.exists():  # set by the runner that started this one: taken just now, or held for a batch
            with open(lock) as f:
                try:
                    fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except OSError:
                    self.wrong("Another batch of this lab owns the model slot (jobs/wide10.lock)", "fuser -v jobs/wide10.lock     # which one. Wait until it has ended")
        # Between two jobs of a batch a last request of the one before may still end, so the batch's own runner does not ask.
        busy = self.requests() if self.usable and os.environ.get("HLAB_SLOT") != "held" else None
        if busy:
            self.wrong(f"The model is answering now: {busy} request{'s' * (busy > 1)} in progress or waiting, from whatever program", "wait until that program has finished, then run this again")
        if self.bad == before:
            self.ok("No Harbor run and no batch of this lab uses the model, and " + ("it answers no request at this moment. A program that uses it now and then can still be there" if busy == 0
                    else "whether anything else does could not be asked"))

    def requests(self):
        """How many requests the engine works on or keeps waiting, from its own numbers (llama-server's --metrics), or None if it does not tell.
        Its key goes to the engine alone and is never printed."""
        engine = next((n for n in say("docker", "ps", "--format", "{{.Names}}")[1].splitlines() if n.endswith("-engine")), None)
        if not engine:
            return None
        args = say("docker", "inspect", engine, "--format", '{{join .Args " "}}')[1]
        address = re.search(r"=([\d.]+)$", say("docker", "inspect", engine, "--format", NETWORKS)[1], re.M)
        port, key = re.search(r"--port[= ](\d+)", args), re.search(r"--api-key[= ]([^\s,]+)", args)
        try:
            ask = urllib.request.Request(f"http://{address[1]}:{port[1] if port else 8080}/metrics", headers={"Authorization": "Bearer " + key[1]} if key else {})
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(ask, timeout=5) as r:
                found = re.findall(r"^llamacpp:requests_(?:processing|deferred) (\d+)", r.read().decode(errors="replace"), re.M)
        except (OSError, ValueError, TypeError, http.client.HTTPException):
            return None
        return sum(map(int, found)) if found else None


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--quiet", action="store_true", help="say only what is wrong, on stderr")
    p.add_argument("--local-llm", action="store_true", help="for scripts/local-llm.sh")
    p.add_argument("--no-awl", action="store_true", help="without the awl build, for a run of another harness")
    p.add_argument("part", nargs="*", help=", ".join(PARTS))
    o = p.parse_intermixed_args(argv)
    if unknown := set(o.part) - set(PARTS):
        p.error(f"no such part: {', '.join(sorted(unknown))}")
    out = sys.stderr if o.quiet else sys.stdout
    if sandboxed():
        print("WRONG  This command runs in awl's sandbox, which hides Docker and the network from commands on purpose. A benchmark cannot start here,\n"
              f"       and this says nothing about whether Docker runs.\n  fix: ask the user to {OWN_WAYS}. Neither is sandboxed.\n"
              "Nothing else was checked, because the sandbox hides most of what a run needs.", file=out)
        return 1
    parts = [x for x in PARTS if x in (o.part or PARTS) and not (x == "proxy" and o.local_llm)]
    r = Ready(o.local_llm, not o.no_awl, o.quiet)
    if not o.quiet:
        print(f"What {'scripts/local-llm.sh' if o.local_llm else 'a run'} needs. The commands are for this folder: {ROOT}\n")
    docker = r.docker() if {"docker", "model", "proxy", "slot"} & set(parts) else True
    for x in parts:
        if x == "proxy" and "model" not in parts and docker:
            r.model()
        if x in ("model", "proxy") and not docker:
            r.skip({"model": "the gateway and the engine, which need Docker", "proxy": "the proxy, local.env and the way to the proxy, which need Docker"}[x])
        elif x != "docker":
            getattr(r, x)()
    if r.bad:
        print(f"\n{r.bad} thing{'s' * (r.bad > 1)} to fix, from the top: a later one can follow from an earlier one. " + ("scripts/ready.py shows the whole list." if o.quiet else "Then run this again."), file=out)
    elif not o.quiet:
        if o.part:
            print("\nNothing wrong with that.")
        elif o.local_llm:
            print("\nA Terminal-Bench run can start: shakedown, causes or full. The datasets of sample, deepswe and check were not looked at (scripts/board_setup.py prepare).")
        else:
            stage, build = os.environ.get("HLAB_STAGE") or "smoke", "" if o.no_awl else f", with awl {os.environ.get('HLAB_SHA') or SHA}"
            print(f"\nA run of scripts/light.sh can start: stage {stage}{build}.")
    return int(bool(r.bad))


if __name__ == "__main__":
    sys.exit(main())
