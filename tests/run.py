#!/usr/bin/env python3
"""Every test, several at a time. The same tests as `python3 -m unittest discover -s tests`, which runs them one by one.

  tests/run.py [-j N] [PART ...]     PART: run only the tests whose name holds one of these texts
"""
import argparse
import io
import os
import platform
import sys
import tempfile
import time
import unittest
from multiprocessing import get_context
from pathlib import Path

HERE = str(Path(__file__).resolve().parent)


def names(suite):
    for x in suite:
        yield from names(x) if isinstance(x, unittest.TestSuite) else [x.id()]


def one(name):
    start, out = time.monotonic(), io.StringIO()
    got = unittest.TextTestRunner(out, verbosity=0).run(unittest.defaultTestLoader.loadTestsFromName(name))
    return name, got.testsRun, len(got.skipped), got.wasSuccessful(), out.getvalue(), time.monotonic() - start


def settle(folder):
    os.environ["TMPDIR"], tempfile.tempdir = folder, folder


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-j", type=int, default=min(6, os.cpu_count() or 1))
    p.add_argument("part", nargs="*")
    o = p.parse_intermixed_args()
    sys.path.insert(0, HERE)
    start = time.monotonic()
    todo = [n for n in names(unittest.defaultTestLoader.discover(HERE)) if not o.part or any(x in n for x in o.part)]
    todo.sort(key=lambda n: "every_state" not in n)  # the longest one first
    if not todo:
        p.error("no such test")
    ran = skipped = failed = 0
    with tempfile.TemporaryDirectory() as tmp:  # a worker process never runs its exit handlers, so this removes what it leaves
        # Forked, since Python 3.14's default leaves a socket file per run, and awl's sandbox has to mask every socket it finds.
        with get_context("fork").Pool(o.j, settle, (tmp,)) as pool:
            for name, n, skips, good, text, seconds in pool.imap_unordered(one, todo):
                ran, skipped, failed = ran + n, skipped + skips, failed + (not good)
                if not good:
                    print(f"{name}, {seconds:.1f} s\n{text}", flush=True)
            pool.close()
            pool.join()
    if ran != len(todo):
        failed += 1
        print(f"{len(todo)} tests found, but {ran} ran")
    print(f"{ran} tests, {failed} failed, {skipped} skipped, {time.monotonic() - start:.1f} s, Python {platform.python_version()}")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
