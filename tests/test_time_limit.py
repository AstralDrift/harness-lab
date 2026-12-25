"""What becomes of awl in the container when its time is up (scripts/awl_board.py)."""
import asyncio
import logging
import re
import subprocess
import sys
import time
import types
from pathlib import Path
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


def board(own):
    """scripts/awl_board.py over a stand-in for awl's adapter, which needs Harbor."""
    mods = {n: types.ModuleType(n) for n in ("arena", "arena.harbor", "arena.harbor.awl_agent")}
    mods["arena.harbor.awl_agent"].Awl = own
    with mock.patch.dict(sys.modules, mods):
        sys.modules.pop("awl_board", None)
        import awl_board
    return awl_board


class Own:
    """awl's adapter: `awl` is what it does in the container, `stop` what becomes of a command as root."""
    logger = logging.getLogger("test_time_limit")

    def __init__(self, awl, stop):
        self.awl, self.stop, self.sent, self.ended = awl, stop, [], False

    async def run(self, instruction, environment, context):
        await self.awl()

    async def exec_as_root(self, environment, command, **more):
        self.sent.append((command, more["cwd"]))
        await self.stop()
        self.ended = True


async def forever():
    await asyncio.sleep(600)


async def soon():
    await asyncio.sleep(0.05)


async def fails():
    raise RuntimeError("no such container")


class Limit(TestCase):
    def setUp(self):
        self.board = board(Own)

    def test_awl_is_stopped_before_the_time_limit_is_told(self):
        agent = self.board.Awl(forever, soon)
        with self.assertRaises(TimeoutError):  # what Harbor makes of its own cancellation, and of nothing else
            asyncio.run(asyncio.wait_for(agent.run("do it", None, None), 0.05))
        self.assertEqual((agent.sent, agent.ended), ([(self.board.STOP, "/")], True))

    def test_a_stop_that_fails_or_hangs_hides_nothing(self):
        for stop in (fails, forever):
            agent = self.board.Awl(forever, stop)
            start = time.monotonic()
            with mock.patch.object(self.board, "WAIT_SECONDS", 0.05), self.assertRaises(TimeoutError), self.assertLogs("test_time_limit", "WARNING"):
                asyncio.run(asyncio.wait_for(agent.run("do it", None, None), 0.05))
            self.assertLess(time.monotonic() - start, 30)

    def test_a_second_cancellation_does_not_reach_the_stop(self):
        async def twice():
            gone = asyncio.Event()
            agent = self.board.Awl(forever, gone.wait)
            run = asyncio.ensure_future(agent.run("do it", None, None))
            for _ in range(2):
                await asyncio.sleep(0.01)
                run.cancel()
            with self.assertLogs("test_time_limit", "WARNING"), self.assertRaises(asyncio.CancelledError):
                await run
            gone.set()
            await asyncio.sleep(0.01)
            return len(agent.sent), agent.ended
        self.assertEqual(asyncio.run(twice()), (1, True))

    def test_an_awl_that_ends_by_itself_is_left_alone(self):
        agent = self.board.Awl(soon, soon)
        asyncio.run(agent.run("do it", None, None))
        failed = self.board.Awl(fails, soon)
        with self.assertRaisesRegex(RuntimeError, "no such container"):
            asyncio.run(failed.run("do it", None, None))
        self.assertEqual((agent.sent, failed.sent), ([], []))


class Container(TestCase):
    """The command itself, in a process namespace that is entered from outside, as `docker exec` does it."""

    def setUp(self):
        main = subprocess.Popen(["unshare", "--user", "--map-root-user", "--pid", "--fork", "--kill-child", "--mount-proc", "sh", "-c", "echo ready; exec sleep 1000"],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True)
        self.addCleanup(main.communicate)
        self.addCleanup(main.kill)
        self.assertEqual(main.stdout.readline(), "ready\n")
        inside = Path(f"/proc/{main.pid}/task/{main.pid}/children").read_text().split()[0]
        self.enter = ["nsenter", "-t", inside, "-U", "-p", "-m", "--preserve-credentials", "bash", "-c"]

    def start(self, command):
        p = subprocess.Popen([*self.enter, command], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)

    def alive(self):
        text = subprocess.run([*self.enter, "for f in /proc/[0-9]*/cmdline; do tr '\\0' ' ' <$f; echo; done"], capture_output=True, text=True).stdout
        return sorted(x.strip() for x in text.splitlines() if re.search(r"\b100\d\b", x))

    def until(self, *wanted):
        end = time.monotonic() + 30
        while not all(any(x.startswith(w) for x in self.alive()) for w in wanted):
            self.assertLess(time.monotonic(), end, self.alive())
            time.sleep(0.05)

    def test_awl_and_all_it_started_go_and_nothing_else(self):
        self.start("sleep 1001")  # another command of Harbor's
        self.start("(setsid sleep 1002 &)")  # a service that ran before awl
        self.until("sleep 1001", "sleep 1002")
        time.sleep(0.1)
        self.start("set -o pipefail; : /installed-agent/awl --trust; (setsid sleep 1003 &); bash -c \"trap '' TERM; : 1004; while :; do sleep 0.1; done\"; echo")
        self.until("sleep 1003", "bash -c trap")
        stop = subprocess.run([*self.enter, "set -o pipefail; " + board(Own).STOP], capture_output=True, text=True, timeout=60)
        self.assertEqual((stop.returncode, stop.stdout, stop.stderr), (0, "", ""))
        self.assertEqual(self.alive(), ["sleep 1000", "sleep 1001", "sleep 1002"])

    def test_without_awl_nothing_is_touched(self):
        stop = subprocess.run([*self.enter, board(Own).STOP], capture_output=True, text=True, timeout=60)
        self.assertEqual((stop.returncode, stop.stdout), (1, "awl's shell is not there\n"))
        self.assertEqual(self.alive(), ["sleep 1000"])
