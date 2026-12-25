"""What a page may show of a trial. Nothing from the task's tests/ or solution/ folder may reach a page, a report or a score.

A model can print a hidden file through a name that no pattern foresees, encoded, or a few words of it at a time, and it can quote it
in its thoughts. So every text is compared with the task's own files under cache/ and with the grader's log of the trial. A text that
shares twelve letters or digits in a row with them, a name or a telling value, is left out whole, and so is one that cannot be compared: a dump, a
long encoded run, or any text at all when a file of the task or the grader's log is missing or cannot be read. Which files a task has, and
whether it has a solution at all, is what its commit under cache/ says. That leaves out harmless texts too, which is the right way to be
wrong. What the task's instruction says is known to every agent and hides nothing. Two limits. A single ordinary word of a test,
or a short answer in a place where nothing marks it as one, is not recognised. Neither are rare encodings: base85, uuencode, octal, rot47, compressed hex.
"""
import base64
import binascii
import codecs
import fnmatch
import html
import json
import os
import re
import stat
import subprocess
import sys
import urllib.parse
from functools import lru_cache
from pathlib import Path

LEFT_OUT = "(left out: it holds, or may hold, something from the task's tests or solution)"
BLIND = "(left out: {}, so nothing can be compared with the task's tests and solution)"
NAME = "(name left out)"
NO_TASK = "the task's own files are not in cache/"
RUN = 12  # letters and digits in a row that a text may not share with a hidden file, unless they are a single word
MOST = 1_000_000  # runs kept per folder. Of larger ones only every n-th is, and a longer piece is needed to be found
# A command that names a hidden place, and the pieces of a path that a wildcard may stand for.
COMMAND = re.compile(r"(^|[\s\"'=:])/?(tests|solution|solutions|oracle|verifier)(/|\b(?!\.))|solve\.sh|test_outputs|test\.patch", re.I)
PLACES, SCRIPTS = ("tests", "solution", "solutions", "oracle", "verifier"), ("solve.sh", "test_outputs.py", "test.sh", "test.patch")
OUTPUT = re.compile(r"(^|[^\w.])/(tests|solution|solutions|oracle|logs/verifier)(/|\b)|solve\.sh|test_outputs|test\.patch", re.I)
# Lines and phrases that programs everywhere share, so they tell nothing about a test.
SHARED = """
#!/bin/bash  #!/usr/bin/env bash  #!/usr/bin/env python3  set -euo pipefail
if __name__ == "__main__": main()  sys.exit(main())  def __init__(self):  raise ValueError(  except Exception as e:  raise AssertionError
with open(path) as f:  with open(path, "r") as f:  with open(path, "w") as f:  with open(path, "rb") as f:  encoding="utf-8")  .read().strip()  .read_text().strip()  f.read()
result = subprocess.run(  subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10, check=True)  subprocess.check_output(  subprocess.Popen(
stdout=subprocess.PIPE, stderr=subprocess.PIPE  stderr=subprocess.STDOUT  result.returncode == 0  result.stdout.strip()  result.stderr
os.path.exists(path)  os.path.join(  os.path.isfile(  os.path.dirname(__file__)  os.environ.get(  Path(__file__).parent  json.loads(  json.load(f)  json.dumps(
for line in f:  for i in range(  for i, line in enumerate(  assert len(  isinstance(  import numpy as np  import pandas as pd  np.testing.assert_allclose(
apt-get update  apt-get install -y  apt-get update && apt-get install -y curl  pip install --no-cache-dir  pip3 install  curl -LsSf https://astral.sh/uv/install.sh | sh
source $HOME/.local/bin/env  /usr/bin/python3  /usr/local/bin  python3 -m pytest  import pytest
test session starts  platform linux -- Python  rootdir: /app  plugins:  collected 1 item  short test summary info  Traceback (most recent call last):  AssertionError: assert
File "/app/  File "/usr/lib/python3  No such file or directory  Permission denied  command not found  Connection refused
"""
INSTALLS = re.compile(r"\s*(Get:|Hit:|Ign:|Fetched|Reading|Building|Need to get|After this|The following|Selecting|Preparing|Unpacking|Setting up|Processing|Collecting|Downloading|"
                      r"Downloaded|Installing|Installed|Requirement|Successfully|Using cached|Resolved|Prepared|debconf|update-alternatives|\+ |% Total|\d+ upgraded|downloading|no checksums|everything's|platform |plugins:|rootdir:|cachedir:|=+ )")
IMPORT = re.compile(r"\s*(?:import\s+([\w., ]+)|from\s+(\w+)[\w.]*\s+import\s+[\w., ()*]+)\s*")
# A value in a test may be the answer: a number of four digits or more, or a quoted word. These say nothing.
VALUE = re.compile(r"""(?<![\w.])\d[\d_]*\.?\d*(?![\w.]*\w)|(?<=")[\w-]{8,}(?=")|(?<=')[\w-]{8,}(?=')""")
ROUND = re.compile(r"[1-9]0+|(?:19|20)\d\d|1024|2048|4096|8192|65535|65536|80[08]\d|5432|3306|6379|__main__|__file__")
# A short answer (42, a word) also turns up where it means nothing. So it hides a text only where it stands as an answer: alone on a line, or at
# most NEAR words from a word that announces one or from a name beside it in the test. What the task's tests compare with is such an answer.
LITERAL = r"""(?:[rbf]?(["'])((?:(?!\1).){2,40})\1|(-?\d[\d_]*(?:\.\d+)?)(?![\w.]))"""
COMPARED = re.compile(r"(?:(?<![!<>=])==|(?<!not )\bassert(?!\w*not)[\w.]*_?eq\w*!?\((?:[^,\n]+,)?|\.to(?:Be|Equal|StrictEqual)\(|^\s*if\b.*!=|\[\s\S+\s=(?=\s)|\bapprox\(|\b(?:expect|answer|want|correct|secret|flag|password)\w*\s*=(?!=))\s*(?:[\w.]+\()?" + LITERAL, re.I)
FOUND = re.compile(LITERAL + r"\s*(?:==|(?<!not )\bin\b)")
ECHOED = re.compile(r"\b(?:echo|printf)\s+(?:-\w+\s+)?[\"']?([^\s\"'$`\\]{2,40})[\"']?\s*>")
ODD = re.compile(r"(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?![A-Z][a-z]+\d+$)[\w-]{5,}")  # a value like no word of any language hides a text wherever it stands
SIZE = re.compile(r"\blen\(|\.count\(|returncode|status|\.shape|\.st_|exit_?code", re.I)  # compared with a number, this is no answer
ANNOUNCE = {"answer", "answers", "result", "expected", "expects", "correct", "solution", "secret", "password", "passwd", "flag", "equals", "must", "should", "assert"}
PLAIN = {"true", "false", "none", "null", "ok", "yes", "no", "pass", "passed", "fail", "failed", "error", "success", "done", "utf-8", "main", "stdout", "stderr", "get", "post"}
GENERIC = {"assert", "assertequal", "stdout", "stderr", "strip", "split", "read", "text", "read_text", "open", "path", "json", "loads", "approx", "pytest", "decode", "lower", "with", "from", "that", "this", "self",
           "line", "lines", "rows", "data", "output", "value", "file", "echo", "printf", "float", "main", "test"}
NEAR = 3
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")
WORDS = re.compile(r"[^\W\d_]+|\d+")
DUMP = re.compile(r"^\s*(?:[0-9a-f]{6,16}:?\s+(?:[0-9a-f]{2,8}\s+){3,}|[0-7]{7}\s+(?:\S{1,3}\s+){6,})", re.I | re.M)


def runs(text, step=1):
    """Every run of RUN letters and digits that crosses from one word into another. Case, spaces and signs do not count."""
    words = WORDS.findall(text.lower())
    joined, starts, at = "".join(words), set(), 0
    for w in words:
        starts.add(at)
        at += len(w)
    next_start, out = len(joined) + RUN, set()
    for i in range(len(joined) - 1, -1, -1):  # next_start: where the next word after i begins
        if i + RUN <= len(joined) and next_start < i + RUN and i % step == 0:
            out.add(joined[i:i + RUN])
        if i in starts:
            next_start = i
    return out


def tellings(text):
    """A file's text without the lines that say nothing of their own."""
    out = []
    for line in text.splitlines():
        if (m := IMPORT.fullmatch(line)) and all(x.strip().split(" ")[0].split(".")[0] in sys.stdlib_module_names for x in (m[1] or m[2]).split(",")):
            continue
        out.append(line)
    return "\n".join(out)


def names_place(command, files=()):
    """Whether a command names a hidden place, also through wildcards."""
    if COMMAND.search(command):
        return True
    for word in re.split(r"[\s\"'`;|&()<>=\\]+", command):
        if not re.search(r"[*?\[{]", word):
            continue
        parts = [re.sub(r"\{([^{}]*)\}?", "*", p) for p in word.lower().split("/")]
        for i, p in enumerate(parts):
            if not re.search(r"[*?\[]", p):
                continue
            literal, inner = re.search(r"[a-z]", re.sub(r"\[[^\]]*\]", "", p)), i < len(parts) - 1
            if (literal or inner and parts[0] == "") and any(fnmatch.fnmatchcase(x, p) for x in PLACES):
                return True
            stem = re.sub(r"\[[^\]]*\]", "", p.rpartition(".")[0] or p)
            if re.search(r"[a-z]", stem) and any(fnmatch.fnmatchcase(x.lower(), p) for x in (*SCRIPTS, *files)):
                return True
    return False


def plain(data):
    """Decoded bytes as text, if they look like text."""
    if len(data) < 8 or sum(32 <= b < 127 or b in (9, 10, 13) for b in data) < 0.9 * len(data):
        return None
    return data.decode("utf-8", "replace")


def decoded(text):
    """(what encoded parts of the text say, whether there is a part that cannot be read)."""
    out, unread = [], bool(DUMP.search(text))
    out += [html.unescape(text)] if "&" in text else []
    out += [urllib.parse.unquote(text)] if re.search(r"%[0-9a-f]{2}", text, re.I) else []
    pairs = [m[0] for m in re.finditer(r"(?:\\x[0-9a-f]{2}){6,}|(?:\b[0-9a-f]{2}[\s,:]+){7,}[0-9a-f]{2}\b|(?<![0-9a-f])(?:[0-9a-f]{2}){8,}(?:\s+(?:[0-9a-f]{2}){8,})*(?![0-9a-f])", text, re.I)]
    out += [plain(bytes.fromhex(re.sub(r"\\x|[\s,:]", "", p))) for p in pairs]
    out += [plain(bytes(n for n in map(int, re.findall(r"\d+", m[0])) if n < 256)) for m in re.finditer(r"(?:\b\d{2,3}\b[\s,]+){7,}\d{2,3}\b", text)]
    for m in re.finditer(r"[A-Za-z0-9+/_-]{12,}={0,2}(?:\s+[A-Za-z0-9+/_-]{4,}={0,2})*", text):
        lines = m[0].split()
        for run in {*lines, "".join(lines)}:
            bare, got = run.rstrip("=").replace("-", "+").replace("_", "/"), []
            for skip in range(4):
                piece = bare[skip:]
                with_end = piece[:len(piece) - (len(piece) % 4 == 1)]
                try:
                    got.append(plain(base64.b64decode(with_end + "=" * (-len(with_end) % 4))))
                except (binascii.Error, ValueError):
                    pass
            if re.fullmatch(r"[A-Z2-7]{16,}", bare):
                got.append(plain(base64.b32decode(bare[:len(bare) // 8 * 8])))
            out += got
        wrapped = len(lines) > 1 and len(lines[0]) >= 40 and all(len(x) == len(lines[0]) for x in lines[:-1])
        for run in ["".join(lines)] if wrapped else lines:
            signs = sum(run.count(c) for c in "/-_")
            unread = unread or len(run) >= 64 and signs <= len(run) / 16 and all(re.search(p, run) for p in ("[a-z]", "[A-Z]", "[0-9]")) \
                and not any(plain(base64.b64decode(run.rstrip("=")[i:][:(len(run.rstrip("=")) - i) // 4 * 4].replace("-", "+").replace("_", "/"))) for i in range(4))
    return [x for x in out if x], unread


def contents(folder):
    """{file: its bytes} of everything under the folder. What cannot be read raises OSError, where Path.rglob would pass over it."""
    def stop(error):
        raise error
    out = {}
    for top, _, names in os.walk(folder, onerror=stop, followlinks=True):
        for file in (Path(top, n) for n in sorted(names)):
            if not stat.S_ISREG(file.stat().st_mode):
                raise OSError("not a file")
            out[file] = file.read_bytes()
    return out


def strings(x):
    """Every text in a JSON value. In the file itself a patch is one long line with escaped ends, which matches nothing that a tool shows."""
    if isinstance(x, (dict, list)):
        return [s for y in ([*x, *x.values()] if isinstance(x, dict) else x) for s in strings(y)]
    if isinstance(x, str) and x[:1] in ("[", "{"):  # SWE-bench keeps lists as JSON in a string
        try:
            return strings(json.loads(x))
        except ValueError:
            pass
    return [x] if isinstance(x, str) else []


def incomplete(task):
    """Why the task's tests/ and solution/ may not be all that belongs to it, or None. Its commit names its files, so a task that ships
    no solution is told from one whose solution is gone."""
    git = lambda *args: subprocess.run(["git", "-C", str(task), *args], capture_output=True, text=True, errors="replace")
    listed = git("ls-tree", "-r", "-z", "--name-only", "HEAD")
    if listed.returncode or not listed.stdout:
        return "the task's folder is in no commit, which does not say what belongs to it"
    changed = git("diff", "--name-only", "HEAD", "--", "tests", "solution")
    return "a file of the task is missing or changed" if changed.returncode or changed.stdout else None


class Guard:
    """Compares texts with one task's hidden files. `task`: the task's folder. `verifier`: the trial's folder with the grader's log.
    `blind`: why nothing can be compared, and so nothing is shown."""

    def __init__(self, task=None, verifier=None, names=()):
        self.blind, self.names, self.files, self.lines, self.runs = BLIND.format(NO_TASK), set(), set(), set(), set()
        if task is None or not task.is_dir():
            return
        texts = []
        try:
            files = {f: data for d in ("tests", "solution") if (task / d).exists() for f, data in contents(task / d).items()}
            if why := incomplete(task) or (None if any((task / "tests") in f.parents for f in files) else NO_TASK):
                self.blind = BLIND.format(why)
                return
            for f, data in files.items():
                self.files.add(f.name)
                if b"\0" not in data[:8192]:
                    texts.append(tellings(data.decode("utf-8", "replace")))
                    if f.suffix == ".json":
                        try:
                            texts.append(tellings("\n".join(strings(json.loads(data)))))
                        except ValueError:
                            pass
            known = (task / "instruction.md").read_text(errors="replace") if (task / "instruction.md").is_file() else ""
            own = len(texts)
            logs = contents(verifier) if verifier and verifier.exists() else {}
            if not logs:
                self.blind = BLIND.format("the grader's folder of this trial is missing or empty")
                return
            texts += [self.grader(f, data.decode("utf-8", "replace")) for f, data in logs.items()]
        except OSError:  # its message would name the file
            self.blind = BLIND.format("a file of the task or of its grader cannot be read")
            return
        self.blind = ""
        whole = "\n".join(texts)
        self.names |= {n.split("::")[-1].split("[")[0] for n in names} | set(re.findall(r"\b(?:def|class|function|func|fn)\s+(\w*[Tt]est\w*)", whole))
        self.names |= {n for f in self.files for n in (f, f.rpartition(".")[0]) if re.search(r"[._-]", n)}
        self.names |= {v for v in VALUE.findall("\n".join(texts[:own])) if not ROUND.fullmatch(v) and (not v[0].isdigit() or sum(c.isdigit() for c in v) >= 4)}
        self.names |= {m[2] for m in re.finditer(LITERAL, "\n".join(texts[:own])) if m[2] and ODD.fullmatch(m[2])}
        self.names = {n for n in self.names if len(n) > 3 and not re.search(rf"(?<![\w.-]){re.escape(n)}(?![\w-])", known)}
        self.answers = self.short("\n".join(texts[:own]), known)
        self.runs = runs(whole, 1 + len(whole) // MOST) - runs(known) - {x for line in SHARED.splitlines() for part in line.split("  ") for x in runs(part)}
        told = {self.squeeze(x) for x in known.splitlines()}
        self.lines = {s for x in whole.splitlines() if len(s := self.squeeze(x)) >= 4} - told
        self.joined = "\n".join(self.lines)

    @staticmethod
    def short(tests, known):
        """{a short value the tests expect: the words beside it there}, without those that the instruction says."""
        out, told, around = {}, set(Guard.tokens(known)), []
        for line in tests.splitlines():
            around = m[1].lower().split("_") if (m := re.match(r"\s*def\s+(\w+)", line)) else around
            found = [m[2] or "" if m[2] else m[3] for p in (COMPARED, FOUND) for m in p.finditer(line)] + ECHOED.findall(line)
            for v in {x.strip().lower() for x in found}:
                number = re.fullmatch(r"-?[\d_.]+", v)
                if v in told or v in PLAIN or not re.search(r"\w\w", v) or number and (ROUND.fullmatch(v) or SIZE.search(line)):
                    continue
                out.setdefault(v, set()).update(w for w in [*around, *re.findall(r"[a-z_]{4,}", line.lower().replace(v, " "))] if len(w) > 3 and w not in GENERIC)
        return out

    @staticmethod
    def tokens(line):
        return [t for x in re.split(r"[\s\"'`=:;,()\[\]{}<>|*/\\]+", line.lower()) if (t := x.rstrip(".!?"))]

    def answered(self, text):
        """Whether a short answer stands in the text as one."""
        for line in ANSI.sub("", text).splitlines() if self.answers else ():
            words = self.tokens(line)
            if " ".join(words) in self.answers:
                return True
            for i, v in enumerate(words):
                if (beside := self.answers.get(v)) is not None:
                    near = {p for w in words[max(0, i - NEAR):i] + words[i + 1:i + 1 + NEAR] for p in (w, *re.split(r"[\W_]+", w))}
                    if near & (ANNOUNCE | beside | self.answers.keys() - {v}):
                        return True
        return False

    @staticmethod
    def squeeze(line):
        return "".join(WORDS.findall(line.lower()))

    def grader(self, file, text):
        """What a file of the grader tells about the tests. What its installers print is no secret."""
        if file.suffix == ".json":
            try:
                tests = json.loads(text)["results"]["tests"]
                self.names |= {part.split("[")[0] for t in tests for part in str(t.get("name", "")).split("::")}
                return "\n".join(str(t.get(k) or "") for t in tests for k in ("name", "message", "trace"))
            except (ValueError, KeyError, TypeError, AttributeError):
                return text
        self.names |= {m.split("[")[0] for m in re.findall(r"::(\w+)", text)}
        return "\n".join(x for x in ANSI.sub("", text).splitlines() if not INSTALLS.match(x))

    def holds(self, text, depth=0):
        """Whether the text holds something hidden, or may."""
        if self.blind:
            return True
        text = ANSI.sub("", text)
        if OUTPUT.search(text):
            return True
        words = set(re.findall(r"[\w-]+(?:\.[\w-]+)*", text))
        if words & self.names or {p for w in words for p in w.split(".")} & self.names or any(" " in n and n in text for n in self.names):
            return True
        for x in (text, text[::-1], codecs.encode(text, "rot13")):
            joined = self.squeeze(x)
            if not self.runs.isdisjoint(joined[i:i + RUN] for i in range(len(joined) - RUN + 1)):
                return True
        lines = [s for x in text.splitlines() if (s := self.squeeze(re.sub(r"^\s*(?:[\w./-]+:)?\d+[\s:|-]", "", x)))]
        if any(len(s) >= 8 and s in self.lines and not s.isalpha() for s in lines):
            return True
        pieces = [s for s in lines if len(s) >= 4]  # a few columns of every line
        if len(set(pieces)) >= 3 and sum(s in self.joined for s in pieces) > len(pieces) / 2:
            return True
        if depth > 2:
            return True
        more, unread = decoded(text)
        return unread or any(x != text and self.holds(x, depth + 1) for x in more)

    def say(self, text):
        """The text, or in its place why it is not shown."""
        if not (text or "").strip():
            return text or ""
        return self.blind if self.blind else LEFT_OUT if self.holds(text) or self.answered(text) else text

    def name(self, text):
        """The same for the name of a tool or a file, in a few words."""
        return NAME if text and self.holds(text) else text

    def step(self, arguments, output):
        """The same for a tool call and what it gave. A call that names a hidden place hides both."""
        arguments, output = arguments or "", output or ""
        if self.blind:
            return self.blind, self.blind
        try:
            given = json.loads(arguments)
            inner = "\n".join(str(v) for v in given.values()) if isinstance(given, dict) else str(given)
            said = "\n".join(v for v in given.values() if isinstance(v, str)) if isinstance(given, dict) else inner  # a number there is a place in a file
        except ValueError:
            said = inner = arguments
        if names_place(arguments, self.files) or names_place(inner, self.files) or self.holds(inner) or self.answered(said):
            return LEFT_OUT, LEFT_OUT
        return arguments, self.say(output)


@lru_cache(maxsize=4)
def guard(task, verifier=None, names=()):
    return Guard(task, verifier, names)
