#!/usr/bin/env python3
"""The public local model board's web filter for Terminal-Bench 2.1: the benchmark's own pages are refused, the rest of the web is open.

  scripts/web_filter.py list FILE                 build the list from the pinned revision of the board's runner, and write it to FILE

The runner has no licence, so nothing of it is copied here: its two files are fetched, compared with their SHA-256, and read
without running them. The list stays outside the task's container.
"""
import argparse
import ast
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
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


def write_list(file, cache):
    tasks = [x for x in (ROOT / "tasks/terminal-bench-2.1.txt").read_text().splitlines() if x and x[0] != "#"]
    entries = build(*(fetched(path, want, cache) for path, want in FILES.items()), tasks)
    if digest(entries) != LIST_SHA256:
        raise Problem(f"the list has the SHA-256 {digest(entries)}, not {LIST_SHA256}")
    file.write_text(json.dumps(entries) + "\n")
    return entries


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    do = p.add_subparsers(dest="do", required=True)
    do.add_parser("list").add_argument("file", type=Path)
    o = p.parse_args(argv)
    try:
        entries = write_list(o.file, o.file.resolve().parent)
        print(f"web filter: {len(entries)} rules, SHA-256 {digest(entries)}")
        return 0
    except (Problem, OSError) as e:
        print(f"web_filter: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
