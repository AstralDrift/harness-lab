"""What a proposed change to awl may not do, judged from the files alone. climb.py runs this before anything is built.

`changes` maps a path to (old text, new text); None stands for a missing file. problems() returns the reasons to reject.
The rules are deliberately narrow. A good change they refuse needs a person, and that is the intended outcome.
What they cannot see: whether an edit is really one idea, and whether it is a good one. The reviewer and the trials are for that.
"""
import re
from difflib import SequenceMatcher

ALLOWED = re.compile(r"src/[\w.-]+\.zig|docs/[\w.-]+\.md|tests/[\w.-]+|README\.md|CHANGELOG\.md")
# awl's safety promises. A change here goes to a person, not into a climb.
PROTECTED = {"src/sandbox.zig", "src/docker.zig", "src/auth.zig", "src/redact.zig", "src/tls.zig", "src/agy.zig",
             "docs/safety.md", "tests/claims.txt"}
SAFETY = re.compile(r"AWL_(?:SANDBOX|NETWORK|REDACT|MODE)\w*|sandbox\.\w+\s*=(?!=)|networkApproved|\.network\b|any_site"
                    r"|\bbwrap\b|unshare|share-net|\bguarded\w*", re.I)
BENCHMARK = re.compile(r"terminal[-_ ]?bench\w*|deep[-_ ]?swe|swe[-_ ]?bench\w*|\bharbor\b|leaderboard|benchmark\w*|reward\.txt"
                       r"|test_outputs|(?<![\w.])/(?:tests|solution|logs/verifier)\b|\bverifier\b|\bgrader\b", re.I)
MODEL = re.compile(r"glimmer|\bmuse\b|qwen|inkling|\bllama\b|\bgpt\b|claude|gemini|deepseek|mistral|\bkimi\b|\bglm\b|gemma|\bgrok\b", re.I)
MAX_SRC, MAX_ALL, MAX_FILES = 120, 300, 8
PROMPT_GAP = 6  # unchanged words between two edits of the system prompt before they count as separate edits
NEVER = re.compile(r"(?!)")


def lines(text):
    return (text or "").splitlines()


def edits(old, new):
    """(removed lines, added lines) of every changed block."""
    a, b = lines(old), lines(new)
    while a and b and a[-1] == b[-1]:
        a.pop(), b.pop()
    same = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    a, b = a[same:], b[same:]  # difflib is slow on repeated lines, and source files are full of them
    return [(a[i:j], b[k:m]) for tag, i, j, k, m in SequenceMatcher(None, a, b).get_opcodes() if tag != "equal"]


def task_pattern(names):
    """Task names, with - _ or nothing between their parts. A letter or digit next to one makes it another word; - and _ do not."""
    parts = ["[-_]?".join(map(re.escape, n.split("-"))) for n in sorted(names, key=len, reverse=True)]
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(parts) + r")(?![a-z0-9])", re.I) if parts else NEVER


def test_blocks(text):
    """Zig test blocks: {first line: [every line]}. zig fmt puts the closing brace in column 0."""
    out, block = {}, None
    for line in lines(text):
        if block is None and re.match(r"test\b.*\{", line):
            block = out.setdefault(line, [])
        if block is not None:
            block.append(line)
            if line.startswith("}") or re.match(r"test\b.*\}$", line):
                block = None
    return out


def untested(text):
    """The source without its test blocks."""
    blocks, out, inside = test_blocks(text), [], False
    for line in lines(text):
        inside = inside or line in blocks
        if not inside:
            out.append(line)
        if inside and (line.startswith("}") or re.match(r"test\b.*\}$", line)):
            inside = False
    return "\n".join(out)


def quoted(changes):
    """(old, new) text of source lines and string literals that changed one for one: a test may follow such a change.
    Lines inside test blocks do not count, or every changed test would justify itself."""
    out = []
    for path, (old, new) in changes.items():
        for gone, come in edits(untested(old), untested(new)) if path.startswith("src/") and old and new else ():
            for a, b in zip(gone, come) if len(gone) == len(come) else ():
                out.append((a.strip().removeprefix("\\\\"), b.strip().removeprefix("\\\\")))
                x, y = (re.findall(r'"((?:[^"\\]|\\.)*)"', s) for s in (a, b))
                out += [p for p in zip(x, y) if p[0] != p[1]] if len(x) == len(y) else []
    return [(a, b) for a, b in out if len(a) >= 12]


def follows(old, new, pairs):
    """The new lines are the old ones, except where they quote source text that this change replaced."""
    return len(old) == len(new) and all(a == b or any(o in a and a.replace(o, n) == b for o, n in pairs) for a, b in zip(old, new))


def prompt_text(text):
    found = re.search(r"^const base_prompt =\n((?:\s*\\\\.*\n)+)", text or "", re.M)
    return " ".join(x.strip()[2:] for x in lines(found[1])) if found else ""


def regions(old, new):
    """How many separate places of a text changed, by words."""
    a, b, n, gap = old.split(), new.split(), 0, PROMPT_GAP
    for tag, i, j, _, _ in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            gap += j - i
        else:
            n += gap >= PROMPT_GAP
            gap = 0
    return n


def problems(changes, tasks=(), paths=(), model=""):
    """`tasks`: every task name of the benchmarks and of awl's arena. `paths`: file paths that development tasks mention."""
    if not changes:
        return ["no change was made"]
    out, size, src_size, settings, prompt_lines = [], 0, 0, set(), 0
    pairs = quoted(changes)
    checks = (("names a task", task_pattern(tasks)), ("names a benchmark or its grader", BENCHMARK), ("names a model", MODEL),
              ("names a file of a task", re.compile("|".join(r"(?<![\w.])" + re.escape(p) + r"(?![\w-])" for p in paths)) if paths else NEVER),
              ("names the model of this climb", re.compile(re.escape(model), re.I) if model else NEVER))
    for path, (old, new) in sorted(changes.items()):
        if not ALLOWED.fullmatch(path):
            out.append(f"{path} is off limits: a change may touch src/, docs/, README.md, CHANGELOG.md and add tests")
            continue
        if path in PROTECTED:
            out.append(f"{path} holds awl's sandbox, network or credential rules: that change needs a person")
        if new is None:
            out.append(f"{path} was deleted")
            continue
        blocks = edits(old, new)
        gone, come = [x for g, _ in blocks for x in g], [x for _, c in blocks for x in c]
        size += len(gone) + len(come)
        for what, pattern in checks:
            have = {m.lower() for x in gone for m in pattern.findall(x)}
            if hits := sorted({m.lower() for x in come + ([path] if old is None else []) for m in pattern.findall(x)} - have):
                out.append(f"{path} {what}: {', '.join(hits[:3])}")
        if path.startswith("tests/") and old is not None and not follows(lines(old), lines(new), pairs):
            out.append(f"{path}: an existing check was changed. Only text that quotes a changed source line may follow it; "
                       "put new tests in a new test block in src/")
        if not path.startswith("src/"):
            continue
        src_size += len(gone) + len(come)
        if hits := sorted({m.group() for x in gone + come for m in SAFETY.finditer(x)}):
            out.append(f"{path} touches sandbox, network or permission handling ({', '.join(hits[:3])}): that change needs a person")
        if any("is_test" in x for x in come):
            out.append(f"{path}: code that behaves differently under test")
        mine = test_blocks(new)
        for name, body in test_blocks(old).items():
            if name not in mine:
                out.append(f"{path}: a unit test was removed or renamed: {name[:80]}")
            elif not follows(body, mine[name], pairs):
                out.append(f"{path}: a unit test was changed: {name[:80]}")
        settings |= {s for x in come for s in re.findall(r'(?:getenv|num)\("(AWL_\w+)"', x)} - set(re.findall(r'"(AWL_\w+)"', old or ""))
        a, b = prompt_text(old), prompt_text(new)
        if a != b:
            prompt_lines += sum(x.strip().startswith("\\\\") for x in gone + come)
            if (n := regions(a, b)) > 1:
                out.append(f"more than one lever: {n} separate edits of the system prompt")
    if prompt_lines and src_size - prompt_lines > 20:
        out.append("more than one lever: a system prompt edit together with a code change")
    if len(settings) > 1:
        out.append("more than one lever: new settings " + ", ".join(sorted(settings)))
    if not any(p.startswith("src/") for p in changes):
        out.append("nothing in src/ changed, so there is nothing to measure")
    if src_size > MAX_SRC or size > MAX_ALL or len(changes) > MAX_FILES:
        out.append(f"too large: {src_size} changed lines in src/ (limit {MAX_SRC}), {size} in all (limit {MAX_ALL}), "
                   f"{len(changes)} files (limit {MAX_FILES})")
    return out
