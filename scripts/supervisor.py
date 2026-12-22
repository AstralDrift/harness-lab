"""The supervisor: a stronger model, reached through the command line of an agent the user already signed in to.

One adapter: a command template, the prompt in, text or JSON out, a timeout, and a strict check of the reply's form.
Presets are in supervisors.json. The user's choice is climbs/supervisor.json, written by `climb.py setup`.
This file never reads or stores a credential. A reply can only answer the question asked: it has no field for a verdict.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import isolate

PRESETS = Path(__file__).with_name("supervisors.json")
LOCAL = ("interactive", "none")  # nothing is sent by climb.py
MAX_ARGUMENT = 100_000  # bytes; Linux refuses one argument over 128 KiB
FORMS = {  # kind: {field: type}
    "brief": {"lever": str, "hypothesis": str, "expected_effect": str, "briefs": list},
    "review": {"decision": str, "reason": str, "instructions": str},
    "explain": {"summary": str},
}


class Bad(Exception):
    """The supervisor gave no usable reply."""


def presets():
    return json.loads(PRESETS.read_text())


def look(argv, timeout=20):
    """Output of a --version or --help call. No prompt is involved."""
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return p.stdout + p.stderr if p.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def version(program):
    return next(iter(look([program, "--version"]).strip().splitlines()), "")[:80]


def examine(conf):
    """What is wrong with this configuration on this machine, without sending a prompt."""
    command, bad = conf["command"], []
    if not shutil.which(command[0]):
        return [f"{command[0]} is not installed or not on PATH"]
    if conf.get("prompt") == "argument" and "{prompt}" not in command:
        bad.append("the command takes the prompt as an argument but has no {prompt}")
    if conf.get("help"):
        text = look([command[0], *conf["help"]])
        flags = [a for a in command[1:] if re.fullmatch(r"--?[a-z][\w-]*", a)] + ([conf["model_flag"]] if conf.get("model") else [])
        missing = [f for f in flags if not re.search(r"(?<![\w-])" + re.escape(f) + r"(?![\w-])", text)]
        if missing:
            bad.append(f"its help does not list {', '.join(missing)}: this version may differ from the preset")
    for name in conf.get("needs_env", ()):
        if not os.environ.get(name):
            bad.append(f"{name} is not set in this shell")
    host = urlsplit(os.environ.get("AWL_URL", "")).hostname or ""
    if "AWL_URL" in conf.get("needs_env", ()) and re.match(r"localhost$|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.", host):
        bad.append("AWL_URL is a local address: the supervisor would take the worker's model slot. Use --supervisor none for that")
    return bad


def tokens(usage, *names):
    got = [usage[n] for n in names if isinstance(usage.get(n), (int, float))]
    return sum(got) if got else None


def unwrap(style, stdout, last):
    """(reply text, usage) from one tool's output. Usage holds only what the tool reported."""
    if style == "text":
        return stdout, {}
    try:
        if style == "codex":
            events = [json.loads(x) for x in stdout.splitlines() if x.startswith("{")]
            done = [e["usage"] for e in events if e.get("type") == "turn.completed" and isinstance(e.get("usage"), dict)]
            if any(e.get("type") == "turn.failed" for e in events) or not last:
                raise Bad("the tool reported a failed turn")
            return last, dict(tokens_in=sum(tokens(u, "input_tokens") or 0 for u in done) if done else None,
                              tokens_out=sum(tokens(u, "output_tokens") or 0 for u in done) if done else None)
        data = json.loads(stdout)
        if style == "claude":
            if data.get("is_error"):
                raise Bad("the tool reported an error")
            return data["result"], dict(tokens_in=tokens(data.get("usage") or {}, "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"),
                                        tokens_out=tokens(data.get("usage") or {}, "output_tokens"), usd=data.get("total_cost_usd"),
                                        model=", ".join(data.get("modelUsage") or {}) or None)
        if data.get("error") or data.get("status", "SUCCESS") != "SUCCESS":
            raise Bad("the tool reported an error")
        if style == "antigravity":
            return data["response"], dict(tokens_in=tokens(data.get("usage") or {}, "input_tokens"),
                                          tokens_out=tokens(data.get("usage") or {}, "output_tokens", "thinking_tokens"))
        models = (data.get("stats") or {}).get("models") or {}  # gemini
        used = [m.get("tokens") or {} for m in models.values()]
        return data["response"], dict(tokens_in=tokens({str(i): u.get("prompt") for i, u in enumerate(used)}, *map(str, range(len(used)))),
                                      tokens_out=tokens({str(i): u.get("candidates") for i, u in enumerate(used)}, *map(str, range(len(used)))),
                                      model=", ".join(models) or None)
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise Bad(f"the tool's output is not what the preset expects ({type(e).__name__})") from None


def parse(kind, text):
    """The answer in `text` as a dict of exactly the fields of its kind. Anything else is refused."""
    if not isinstance(text, str) or "{" not in text or "}" not in text:
        raise Bad("no JSON object in the reply")
    try:
        got = json.loads(text[text.index("{"):text.rindex("}") + 1])
    except ValueError:
        raise Bad("the reply holds no single valid JSON object") from None
    form = FORMS[kind]
    if not isinstance(got, dict) or set(got) != set(form):
        raise Bad(f"the reply must have exactly these fields: {', '.join(form)}")
    if wrong := [k for k, t in form.items() if not isinstance(got[k], t)]:
        raise Bad(f"wrong type: {', '.join(wrong)}")
    if kind == "brief":
        if not (1 <= len(got["briefs"]) <= 3 and all(isinstance(b, str) and 20 <= len(b) <= 8000 for b in got["briefs"])):
            raise Bad("briefs must be 1 to 3 texts of 20 to 8000 characters")
        if not all(got[k].strip() for k in ("lever", "hypothesis", "expected_effect")):
            raise Bad("lever, hypothesis and expected_effect must not be empty")
    if kind == "review":
        if got["decision"] not in ("approve", "repair", "reject"):
            raise Bad("decision must be approve, repair or reject")
        if not got["reason"].strip() or (got["decision"] == "repair" and not got["instructions"].strip()):
            raise Bad("a reason is needed, and instructions for a repair")
    return got


def call(conf, prompt, *, view, at, hide, log):
    """One call. Returns (reply text or None, record for the accounts)."""
    log.mkdir(parents=True, exist_ok=True)
    record = dict(tool=conf["name"], version=conf.get("version"), model=conf.get("model"), ok=False, tokens_in=None, tokens_out=None, usd=None)
    start = time.monotonic()
    if not shutil.which(conf["command"][0]):
        return None, dict(record, seconds=0, problem=f"{conf['command'][0]} is not installed or not on PATH", missing=True)
    if conf["prompt"] == "argument" and len(prompt.encode()) > MAX_ARGUMENT:
        return None, dict(record, seconds=0, problem="the prompt is too long for an argument")
    with tempfile.TemporaryDirectory(prefix="hlab-") as tmp:
        fill = {"{prompt}": prompt, "{out}": f"{tmp}/last"}
        command = [fill.get(a, a) for a in conf["command"]]
        if conf.get("model") and conf.get("model_flag"):
            command[-2:-2] = [conf["model_flag"], conf["model"]]  # before the last option, which may be -p PROMPT
        env = {k: v for k, v in os.environ.items() if not k.startswith("HLAB_") and (conf.get("needs_env") or not k.startswith("AWL_"))}
        env.update(conf.get("env") or {})
        code, why = isolate.run(isolate.supervisor(command, view=view, at=at, hide=hide), timeout=conf["timeout"], env=env,
                                stdin=prompt if conf["prompt"] == "stdin" else None, out=log / "stdout", err=log / "stderr")
        last = Path(tmp, "last").read_text(errors="replace") if Path(tmp, "last").is_file() else ""
    record["seconds"] = round(time.monotonic() - start, 1)
    if why or code:
        return None, dict(record, problem=why or f"it exited with {code}")
    try:
        text, usage = unwrap(conf["reply"], (log / "stdout").read_text(errors="replace"), last)
    except Bad as e:
        return None, dict(record, problem=str(e))
    return text, dict(record, ok=True, **{k: v for k, v in usage.items() if v is not None})
