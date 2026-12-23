"""awl against another harness: the schedule, what each is started with, and what the report may claim."""
import asyncio
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import types
from pathlib import Path
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ab
import ledger
import versus
from test_ab import Lab


class Versus(Lab):
    def setUp(self):
        super().setUp()
        (self.lab / "bin/harbor").write_text((self.lab / "bin/harbor").read_text().replace(
            'json.dumps([job, task,', 'json.dumps([job, task, sys.argv, os.environ["PYTHONPATH"],'))
        awl = dict(self.exp["arms"][1], label="awl")
        self.exp.update(tasks=["x", "y"], arms=[awl, dict(label="pi", agent="pi")])
        p = mock.patch.dict(os.environ, HLAB_CTX="524288")
        p.start()
        self.addCleanup(p.stop)

    def test_the_lead_changes_and_each_gets_its_own_settings(self):
        self.assertEqual(self.ab("run")[0], 0)
        ran = self.ran()
        self.assertEqual([(r[0], r[1]) for r in ran], [("awl-verify-500-awl", "x"), ("awl-verify-501-pi", "x"), ("awl-verify-502-pi", "y"), ("awl-verify-503-awl", "y")])
        awl, pi = ran[0], ran[1]
        same = lambda argv: argv[argv.index("run"):argv.index("-a")]
        self.assertEqual([x.replace("500-awl", "N") for x in same(awl[2]) if x != "-m"],
                         [x.replace("501-pi", "N") for x in same(pi[2])[:len(same(awl[2]))]])
        self.assertEqual((awl[4]["AWL_THINK_MAX"], awl[4]["AWL_MAX_TOKENS"]), ("64", "0"))
        self.assertEqual(pi[4], {})  # nothing of awl's reaches the other harness
        self.assertEqual(pi[3], str(ab.HERE))
        text = " ".join(pi[2])
        for part in ("-m openai/m", "-a pi_agent:Pi", "--effort xhigh", "version=1.2.0", "context_window=524288", "max_tokens=524288", "--cpus ignore"):
            self.assertIn(part, text)
        self.assertEqual([r["sha256"] for r in self.state()][1], "Pi 1.2.0")

    def test_three_harnesses_take_turns(self):
        self.exp.update(tasks=["x", "y"], arms=[self.exp["arms"][0], dict(label="pi", agent="pi", env={"WINDOW": "128000"}), dict(label="goose", agent="goose")])
        self.assertEqual(self.ab("run")[0], 0)
        self.assertEqual([r[0].split("-", 2)[2] for r in self.ran()], ["500-awl", "501-pi", "502-goose", "503-pi", "504-goose", "505-awl"])
        self.assertIn("context_window=128000", self.ran()[1][2])
        self.assertIn("context_limit=524288", self.ran()[2][2])
        text = self.ab("report")[1]
        self.assertIn("## pi against awl", text)
        self.assertIn("## goose against awl", text)

    def test_refusals(self):
        good = self.exp["arms"]
        for arms, why in ((good + [dict(label="old", **{k: v for k, v in good[0].items() if k != "label"})], None), ([good[0], dict(label="p", agent="cline")], "agent (pi, oppi, goose)"),
                          ([good[0], dict(label="p", agent="pi", env={"AWL_CTX": "1"})], "only setting is WINDOW"), ([good[0], dict(label="p", agent="pi", env={"WINDOW": "128K"})], "only setting is WINDOW"),
                          ([good[0], dict(good[0])], "different labels"), ([dict(good[0], label=x) for x in "abc"], "exactly two arms")):
            self.exp["arms"] = arms
            code, _, err = self.ab("check")
            self.assertEqual(code, 0 if why is None else 1, err)
            self.assertIn(why or "", err)
        self.exp["arms"] = good
        with mock.patch.dict(os.environ):
            del os.environ["HLAB_CTX"]
            self.assertIn("HLAB_CTX is not set", self.ab("check")[2])

    def test_a_changed_adapter_or_pin_is_another_experiment(self):
        self.ab("run")
        name, args, files = ab.AGENTS["pi"]
        with mock.patch.dict(ab.AGENTS, pi=(name, [*args, "--ak", "x=1"], files)):
            self.assertIn("awl-verify-501-pi was run with a different adapter_sha256", self.ab("run")[2])

    def test_a_repeated_call_is_a_note_and_a_gap_does_not_end_the_comparison(self):
        self.outcomes(_501="500", _502="noverdict")
        self.ab("run")
        self.assertEqual([r["status"] for r in self.state()], ["scored", "scored", "infra", "scored"])
        text = self.ab("report")[1]
        self.assertIn("The same over the tasks that do:\n\n## Score and cost, 1 tasks", text)
        self.assertIn("1 calls with a status other than 200: pi x", text)
        self.assertIn("No interval from 1 tasks", text)

    def test_the_ledger_refuses_it(self):
        self.ab("run")
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(ledger.main(["add", str(self.lab / "exp.json"), "--lab", str(self.lab), "--hypothesis", "h", "--file", str(self.lab / "l")]), 1)
        self.assertIn("not for comparisons", err.getvalue())


class Standing(TestCase):
    def rows(self, *solved):
        one = lambda i, arm, passed, out: dict(job=f"{arm}{i}", arm=arm, pair=i, task=f"t{i}", status="scored", passed=passed, prompt=0, cached=0, tokens=out)
        return [r for i, (a, b, x, y) in enumerate(solved) for r in (one(i, "awl", a, x), one(i, "pi", b, y))]

    def test_a_clear_lead_and_none(self):
        price = [1, 0, 1]
        text = ab.standing(self.rows(*[(0, 1, 1000, 500)] * 6), "awl", "pi", price)
        self.assertIn("- Score: pi minus awl +100.0 points, 95% interval over tasks [+100.0, +100.0], so pi is ahead", text)
        self.assertIn("- Overall 70: pi minus awl +85.0 points", text)  # 100 against 0.3 * 50
        text = ab.standing(self.rows(*[(1, 0, 1000, 1000)] * 3, *[(0, 1, 1000, 1000)] * 3), "awl", "pi", price)
        self.assertIn("- Overall 50: pi minus awl +0.0 points", text)
        self.assertEqual(text.count("neither is shown to be ahead"), 3)
        self.assertIn("tried once per arm", text)


class Write(Lab):
    def test_the_experiment_file(self):
        repo = self.lab / "cache/terminal-bench-2-1"
        commit = subprocess.run([*self.data, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        binary = self.lab / "awl-new"
        binary.write_text(f"#!/bin/sh\necho 'awl 9.9 ({commit[:7]})' # AWL_CTX\n")
        binary.chmod(0o755)
        (self.lab / "tasks.txt").write_text("# list\nx\ny\n")
        args = ["r1", str(binary), "HEAD", "--first-job", "600", "--awl-repo", str(repo), "--tasks", str(self.lab / "tasks.txt"), "--lab", str(self.lab)]

        def call(*more):
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
                return versus.main([*args, *more]), out.getvalue() + err.getvalue()
        for more, why in ((["--window", "goose=1"], "does not take part"), (["--env", "AWL_CTX"], "NAME=VALUE"), (["--window", "pi=many"], "WINDOW")):
            code, text = call(*more)
            self.assertEqual(code, 1)
            self.assertIn(why, text)
        code, text = call("--env", "AWL_CTX=128000", "--against", "pi", "oppi", "--window", "pi=128000")
        self.assertEqual(code, 0, text)
        self.assertIn("2 tasks, 3 arms, jobs 600 to 605", text)
        exp = json.loads((self.lab / "scorecard/filled/r1.json").read_text())
        self.assertEqual([a["env"] for a in exp["arms"]], [{"AWL_CTX": "128000"}, {"WINDOW": "128000"}, {}])
        self.assertEqual(ab.source(exp["arms"][0]).read_text(), f"commit {commit}\n")
        self.assertIn("File exists", call()[1])
        binary.write_text("#!/bin/sh\necho 'awl 9.9 (0000000)'\n")
        args[0] = "r2"
        self.assertIn("which is not commit", call()[1])


class PiAdapter(TestCase):
    """The adapter's own part, on a stand-in for Harbor's class. The real one is proved by a run in a container."""

    def adapter(self, command):
        class HarborPi:
            def __init__(self, context_window=None, max_tokens=None):
                self.sent, self.options = [], types.SimpleNamespace(context_window=context_window, max_tokens=max_tokens)

            def _build_custom_models_json(self, access, model_id):
                return access and {"providers": {"p": {"models": [{"id": model_id}]}}}

            async def run(self, instruction, environment, context):
                import shlex
                await self.exec_as_agent(environment, command="mkdir x")
                await self.exec_as_agent(environment, command=command.format(shlex.quote(instruction)), env={})

            async def exec_as_agent(self, environment, command, env=None):
                self.sent.append(command)
        names = ["harbor", "harbor.agents", "harbor.agents.installed", "harbor.agents.installed.pi"]
        mods = {n: types.ModuleType(n) for n in names}
        mods[names[-1]].Pi, mods[names[-1]].PiOptions = HarborPi, object
        with mock.patch.dict(sys.modules, mods):
            sys.modules.pop("pi_agent", None)
            import pi_agent
            sys.modules.pop("pi_agent")
        return pi_agent.Pi

    def test_window_and_reply_limit(self):
        Pi = self.adapter("")
        model = lambda pi: pi._build_custom_models_json(True, "m")["providers"]["p"]["models"]
        self.assertEqual(model(Pi(context_window=524288, max_tokens=9)), [{"id": "m", "contextWindow": 524288, "maxTokens": 9}])
        self.assertEqual(model(Pi()), [{"id": "m"}])
        self.assertIsNone(Pi(max_tokens=9)._build_custom_models_json(None, "m"))

    def test_the_text_goes_in_a_file_and_arrives_unchanged(self):
        text = "It's a\n\"$HOME\" `task` with 2>&1\n\n"

        class Box:
            async def upload_file(self, source, target):
                self.got, self.target, self.mode = Path(source).read_text(), target, Path(source).stat().st_mode & 0o777
        box, pi = Box(), self.adapter("pi --print {} 2>&1 </dev/null")()
        asyncio.run(pi.run(text, box, None))
        self.assertEqual((box.got, box.mode, pi.sent[0]), (text, 0o644, "mkdir x"))
        self.assertNotIn("task", pi.sent[1])
        with tempfile.NamedTemporaryFile("w") as file:
            file.write(text)
            file.flush()
            shell = pi.sent[1].replace(box.target, file.name).replace("pi --print", "printf %s")
            self.assertEqual(subprocess.run(["bash", "-c", shell], capture_output=True, text=True).stdout, text)
        with self.assertRaisesRegex(ValueError, "command has changed"):
            asyncio.run(self.adapter("pi --print --prompt={}")().run(text, box, None))
