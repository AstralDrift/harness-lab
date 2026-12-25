#!/usr/bin/env python3
"""What the model server runs, read from the engine's real arguments, and what the public board publishes about its own.

  scripts/server.py show SERVER.txt                          in words
  scripts/server.py same SERVER.txt EXPERIMENT.json OLD.txt  exit 1 when the trials so far, or the rules, are for another server

scripts/local-llm.sh saves the arguments as jobs/pages/NAME/server.txt. Only options known here are told, and of a path only the name
of a model file, so no key and no private path gets into the rules or a page.
"""
import json
import re
import sys
from pathlib import Path

NUMBER, KIND, FILE = r"-?\d+(?:\.\d+)?", r"[a-z][a-z0-9_,-]{0,40}", r"[\w.+@-]+\.gguf"
OPTIONS = {  # what we call it: (llama-server's names for it, what its value may look like)
    "model": (("-m", "--model"), FILE), "repo": (("-hf", "-hfr", "--hf-repo"), r"[\w.-]+/[\w.:-]+"), "repo file": (("-hff", "--hf-file"), FILE),
    "draft": (("-md", "--model-draft", "--spec-draft-model"), FILE), "draft repo": (("-hfd", "-hfrd", "--hf-repo-draft", "--spec-draft-hf"), r"[\w.-]+/[\w.:-]+"),
    "draft kind": (("--spec-type",), KIND), "draft most": (("--draft", "--draft-n", "--draft-max", "--spec-draft-n-max"), NUMBER),
    "keys": (("-ctk", "--cache-type-k"), KIND), "values": (("-ctv", "--cache-type-v"), KIND),
    "draft keys": (("-ctkd", "--cache-type-k-draft", "--spec-draft-type-k"), KIND), "draft values": (("-ctvd", "--cache-type-v-draft", "--spec-draft-type-v"), KIND),
    "context": (("-c", "--ctx-size"), NUMBER), "slots": (("-np", "--parallel"), NUMBER),
    "temperature": (("--temp", "--temperature"), NUMBER), "top_p": (("--top-p",), NUMBER), "top_k": (("--top-k",), NUMBER), "min_p": (("--min-p",), NUMBER),
    "repeat penalty": (("--repeat-penalty",), NUMBER), "presence penalty": (("--presence-penalty",), NUMBER), "frequency penalty": (("--frequency-penalty",), NUMBER),
    "seed": (("-s", "--seed"), NUMBER)}
RULE = "Server, from the engine's own arguments: "
UNREAD = "Server: the engine's arguments were not read when these rules were written. scores.md gives those of the run."
# github.com/NielsRogge/harbor-hf-jobs at d6dac67, read on 2026-12-23: the row muse15-q4 and the suite new2-tb21-pi in scripts/gpu_queue.py, scripts/serve_llama.sh, PLAN.md.
BOARD = ("The public board's own server, as far as its published runner says (github.com/NielsRogge/harbor-hf-jobs at d6dac67): llama.cpp b13119 with the UD-Q4_K_XL file of unsloth/Muse-Glimmer-1.5-30B-GGUF, "
         "262144 tokens for each of 4 slots, temperature 1.0, top_p 0.95. The runner's settings for this row name no top_k, no draft model and no key-value cache type. "
         "What its server really ran with for these three is not known to us. Where the two servers differ, a difference between the scores need not come from the harness.")


def parse(text):
    """{what: value} for the known options. A later one wins, as in llama-server. A value of another form is not taken over."""
    first, _, rest = text.partition("\n")
    mounts = [x.split(" -> ") for x in rest.splitlines() if x.count(" -> ") == 1]
    names, out, words = {n: k for k, (ns, _) in OPTIONS.items() for n in ns}, {}, first.replace('"', " ").replace("'", " ").split()
    for word, after in zip(words, [*words[1:], ""]):
        name, eq, value = word.partition("=")
        if name not in names:
            continue
        value = value if eq else after
        for source, target in sorted(mounts, key=lambda m: -len(m[1])):  # the name the file has outside the container
            if value == target or value.startswith(target.rstrip("/") + "/"):
                value = source + value[len(target):]
                break
        what = names[name]
        form = OPTIONS[what][1]
        value = value.rstrip("/").split("/")[-1] if form is FILE else value
        if re.fullmatch(form, value):
            out[what] = value
        elif not (name == "-c" and what in out):  # `sh -c`, or a value that is not told
            out.setdefault(what, "named, in a form that is not shown here")
    if out.get("context", "0")[0] not in "-0123456789":
        del out["context"]
    if not mounts:  # an older record lists the mounted files behind the arguments, without saying where they were mounted
        seen = [w.split("/")[-1] for w in words if re.fullmatch(FILE, w.split("/")[-1])]
        out["mounted"] = ", ".join(x for x in dict.fromkeys(seen) if x not in out.values())
    return out


def told(text):
    """The server in words. An option that the arguments do not name is said to be so, since the default can change with the build."""
    x = parse(text)
    unnamed = "not named, so the engine's default"
    kind = "; ".join([*([x["draft kind"]] if "draft kind" in x else []), *([f"up to {x['draft most']} tokens ahead"] if "draft most" in x else [])])
    draft = x.get("draft") or x.get("draft repo") or (None if "draft kind" not in x else "no file named")
    out = ["model file " + (x.get("model") or ", ".join(x[k] for k in ("repo", "repo file") if k in x) or "not named in the arguments")
           + (f" (also mounted: {x['mounted']})" if x.get("mounted") else ""),
           "speculative draft model " + (draft + (f" ({kind})" if kind else "") if draft else "none named"),
           f"key-value cache types: keys {x.get('keys', unnamed)}, values {x.get('values', unnamed)}"
           + (f", the draft's keys {x.get('draft keys', unnamed)}, its values {x.get('draft values', unnamed)}" if draft else ""),
           "context " + (unnamed if "context" not in x else "the model's own size (the engine was given 0)" if x["context"] == "0" else f"{x['context']} tokens") + (f" over {x['slots']} slot{'s' * (x['slots'] != '1')}" if "slots" in x else ""),
           "sampling " + ", ".join(f"{k} {x.get(k, unnamed)}" for k in ("temperature", "top_p", "top_k", "min_p"))
           + "".join(f", {k} {x[k]}" for k in ("repeat penalty", "presence penalty", "frequency penalty", "seed") if k in x)]
    return "; ".join(out)


def rule(file=None, compare=True):
    """The line for an experiment's rules. `file`: the saved arguments, if there are any. `compare`: with what is known of the board's server."""
    text = Path(file).read_text() if file else ""
    return (RULE + told(text) + ". It is the same for every harness." if text.strip() else UNREAD) + (" " + BOARD if compare else "")


def section(files, compare=True):
    """For scores.md. files: {experiment's name: its server.txt}."""
    said = {name: told(f.read_text()) if f.is_file() and f.read_text().strip() else None for name, f in files.items()}
    lines = [f"- Here ({name}): " + (f"{x}. Read from the engine's own arguments." if x else "the engine's arguments were not recorded, so its settings are not known.") for name, x in said.items()]
    return "\n".join(["## The model server", "", *lines, *(["- " + BOARD] if compare else [])])


def digits(text):
    """The text with 1.0 written as 1."""
    return re.sub(r"(?<![\w.-])(\d+)\.(\d*?)0+(?!\w|\.\d)", lambda m: m[1] + (f".{m[2]}" if m[2] else ""), text)


def options(text, files=()):
    """{option: its values in order}, without keys. `files`: the mounted ones, which are listed behind the arguments in no fixed order. Of an
    option known here the last value counts, under any of its names. Another one that is given twice may add up, so all of its values count."""
    names, out, words = {n: k for k, (ns, _) in OPTIONS.items() for n in ns}, {}, digits(text.partition("\n")[0]).split()
    while words and words[-1] in files:
        out.setdefault("files", []).append(words.pop())
    out["files"], at = sorted(out.get("files", [])), None
    for i, word in enumerate(words):
        if re.match(r"--?[A-Za-z]", word):
            at, eq, value = word.partition("=")
            shell = at == "-c" and not re.fullmatch(NUMBER, value or " ".join(words[i + 1:i + 2]))  # `sh -c`
            at = names[at] if at in names and not shell else at
            if at in OPTIONS:
                out[at] = []
            out.setdefault(at, []).append([value] if eq else [])
        else:
            out.setdefault(at, [[]])[-1].append(word)
    return {k: v for k, v in out.items() if k != "--api-key"}


def other(new, exp, old=None):
    """Why this server is not the one that the experiment's rules name or that its trials so far had, or None."""
    for line in exp.get("rules", {}).get("text", []):
        if line.startswith(RULE) and not digits(line).startswith(digits(RULE + told(new) + ". ")):
            return "the engine runs with other settings than the rules of this experiment name"
    mounts = [sorted(x for x in text.splitlines()[1:] if " -> " in x) for text in (new, old or "")]
    files = {x.split(" -> ")[0] for lines in mounts for x in lines}
    if old and (options(old, files) != options(new, files) or all(mounts) and mounts[0] != mounts[1]):  # an older record has no mounts
        return "the engine runs with other arguments than during the trials so far"
    return None


def main(argv):
    if argv[:1] == ["show"] and len(argv) == 2:
        print(told(Path(argv[1]).read_text()))
        return 0
    if argv[:1] == ["same"] and len(argv) == 4:
        old = Path(argv[3])
        why = other(Path(argv[1]).read_text(), json.loads(Path(argv[2]).read_text()), old.read_text() if old.is_file() else None)
        if why:
            print(f"server: {why}. Start it as it was, or write a new experiment", file=sys.stderr)
        return bool(why)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
