"""The release check: its draw, its two datasets in cache/, its oracle and what its pages say."""
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from unittest import TestCase, mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import ab
import board_setup
import hidden
import index
import release_check
import score
import versus

COMMIT = "0123456789abcdef0123456789abcdef01234567"
IMAGE = "FROM swebench/made.up:latest\n\nWORKDIR /testbed\n"
TOML = {"tb4": '[agent]\ntimeout_sec = 28800.0\n[environment]\ncpus = 4\nmemory_mb = 4096\ndocker_image = "a:env@sha256:1"\n[verifier]\nenvironment_mode = "separate"\n[verifier.environment]\ndocker_image = "a:grader@sha256:2"\n',
        "ml": "[verifier]\ntimeout_sec = 3000\n\n[agent]\ntimeout_sec = 3000\n\n[environment]\ncpus = 4\nmemory = '8G'\n"}
SWEBENCH_CRASH = 'Traceback (most recent call last):\n  File "/root/.cache/uv/x/lib/python3.15/site-packages/modal/__init__.py", line 7, in <module>\nRuntimeError: This version of Modal does not support Python 3.15+\n'
HARBOR = '''#!/usr/bin/env python3
import json, os, pathlib, sys
if "--version" in sys.argv:
    sys.exit(print("0.24.0"))
arg = dict(zip(sys.argv, sys.argv[1:]))
job, task = arg["--job-name"], arg["-i"]
with open("oracle.jsonl", "a") as f:
    f.write(json.dumps([job, task, sys.argv, os.environ["HLAB_HISTORY"]]) + "\\n")
print("THE SOLUTION")
kind = json.load(open("oracle.json")).get(task, 1)
trial = pathlib.Path("jobs", job, task[:32] + "__x")
(trial / "verifier").mkdir(parents=True)
(trial / "verifier/test-stdout.txt").write_text(kind if isinstance(kind, str) else "THE TESTS")
(trial / "result.json").write_text(json.dumps(dict(task_name=task, exception_info=None if kind is not None else dict(exception_type="RuntimeError", exception_message="THE SOLUTION"),
                                                   verifier_result=None if kind is None else dict(rewards=dict(reward=kind if isinstance(kind, int) else 0)))))
'''


def committed(folder):
    for args in (["init", "-q"], ["add", "-A", "-f"], ["commit", "-qm", "tasks"]):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@localhost", "-c", "commit.gpgsign=false", "-C", str(folder), *args], check=True)
    return subprocess.run(["git", "-C", str(folder), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()


def made_up(lab):
    """Both datasets with every eligible task, and patches that make the scripts take them for the real ones."""
    for name in ("tb4", "ml"):
        part = {"tb4": release_check.TB4, "ml": release_check.ML}[name]
        for (p, _), names in release_check.eligible().items():
            for t in names if p == part else ():
                for file, text in (("task.toml", TOML[name]), ("environment/Dockerfile", IMAGE), ("instruction.md", "do it"), ("tests/test.sh", "true"), ("solution/solve.sh", "true")):
                    (lab / name / "tasks" / t / file).parent.mkdir(parents=True, exist_ok=True)
                    (lab / name / "tasks" / t / file).write_text(text)
    pins = {k: board_setup.DATASETS[k]._replace(pin=committed(lab / k)) for k in ("tb4", "ml")}
    return pins, dict(TB4=lab / "tb4", ML=lab / "ml")


class Datasets(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.data = Path(tmp.name)
        cls.pins, cls.places = made_up(cls.data)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lab = Path(tmp.name).resolve()
        (self.lab / "cache").mkdir()
        (self.lab / "jobs").mkdir()
        (self.lab / "cache/gateway-net.yaml").write_text((ROOT / "compose/gateway-net.yaml.in").read_text().replace("@NET@", "net"))
        for p in (mock.patch.multiple(board_setup, **self.places), mock.patch.dict(board_setup.DATASETS, self.pins)):
            p.start()
            self.addCleanup(p.stop)

    def cli(self, *args, code=0):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(release_check.main([*args, "--lab", str(self.lab)]), code, err.getvalue())
        return out.getvalue() + err.getvalue()


class Lists(TestCase):
    def test_the_order_of_the_deepswe_run_stays(self):
        """The new lists must not count as tasks that awl was developed with: that would deal the 113 anew."""
        got = board_setup.ordered(board_setup.read(ROOT / "tests/deepswe-v1.0.txt"))
        self.assertEqual(len(got), 113)
        self.assertEqual(got[:8], ["oxvg-structural-selector-preservation", "abs-module-cache-flags", "adaptix-name-mapping-aliases", "etree-xml-diff-patch",
                                   "skrub-duration-encoding", "prometheus-typed-label-sorting", "kgateway-consistent-hash-policy", "koota-query-predicates"])
        self.assertEqual(board_setup.worked_on() & {t for names in release_check.eligible().values() for t in names}, set())

    def test_the_eligible_tasks(self):
        got = release_check.eligible()
        self.assertEqual({k: len(set(v)) for k, v in got.items()}, {(release_check.TB4, ""): 37, **{(release_check.ML, x): n for x, n in dict(c=30, cpp=11, java=43, php=43, ruby=42).items()}})
        names = {t for v in got.values() for t in v}
        for gone in ("caddyserver__caddy-5404", "fmtlib__fmt-3863", "jekyll__jekyll-8761", "jekyll__jekyll-8771", "prometheus__prometheus-10633", "cad-model", "uefi-bootkit", "formal-crypto"):
            self.assertNotIn(gone, names)
        self.assertEqual(names & set(board_setup.read(ROOT / "tasks/terminal-bench-2.1.txt")), set())


class Draw(Datasets):
    def test_the_first_of_each_group_by_their_hash(self):
        text = self.cli("draw", COMMIT)
        draw = release_check.drawn(self.lab)
        self.assertEqual([(g["part"], g["group"], len(g["tasks"])) for g in draw["groups"]], [(release_check.TB4, "", 4), *((release_check.ML, x, 2) for x in ("c", "cpp", "java", "php", "ruby"))])
        for g in draw["groups"]:
            key = lambda t, part=g["part"]: hashlib.sha256(f"{COMMIT}/{part}/{t}".encode()).hexdigest()
            self.assertEqual(g["tasks"], sorted(release_check.eligible()[g["part"], g["group"]], key=key)[:len(g["tasks"])])
        self.assertEqual(sum(line[:1] in "* " and line[2:5].strip().isdigit() for line in text.splitlines() if line), 37 + 169)  # the whole order
        self.assertEqual(text.partition("to be run:\n")[2].split("\n\n")[0].split("\n"), release_check.tasks(draw))
        self.assertNotEqual(release_check.order("f" * 40), release_check.order(COMMIT))
        self.assertIn("all 40 digits", self.cli("draw", COMMIT[:12], code=1))

    def test_there_is_no_second_draw(self):
        self.cli("draw", COMMIT)
        draw = release_check.drawn(self.lab)
        draw["oracle"][draw["groups"][0]["tasks"][1]] = "fails"
        release_check.save(self.lab, draw)
        self.cli("replace", draw["groups"][0]["tasks"][1], "it", "needs", "a", "GPU")
        now = release_check.drawn(self.lab)
        self.assertIn(f"(replaced by {now['groups'][0]['tasks'][1]}: it needs a GPU)", self.cli("draw", COMMIT))
        self.assertEqual(release_check.drawn(self.lab), now)

    def test_only_a_task_that_its_own_solution_does_not_pass_is_replaced_and_only_before_the_run(self):
        self.cli("draw", COMMIT)
        draw = release_check.drawn(self.lab)
        order, task = release_check.order(COMMIT)[release_check.ML, "php"], draw["groups"][4]["tasks"][0]
        self.assertIn("oracle has not run on it", self.cli("replace", task, "why", code=1))
        for said, code in (("passes", 1), ("no verdict: RuntimeError", 0)):
            draw["oracle"][task] = said
            release_check.save(self.lab, draw)
            self.cli("replace", task, "why", code=code)
        now = release_check.drawn(self.lab)
        self.assertEqual(now["groups"][4]["tasks"], [order[2], order[1]])
        self.assertEqual(now["replaced"], [dict(task=task, by=order[2], oracle="no verdict: RuntimeError", reason="why")])
        self.assertIn("is not among the drawn", self.cli("replace", task, "why", code=1))
        now["oracle"][order[2]] = "fails"
        release_check.save(self.lab, now)
        self.assertIn("say why", self.cli("replace", order[2], code=1))
        filled = self.lab / "scorecard/filled"
        (filled / "rel.json").write_text(json.dumps(dict(name="rel", purpose="check", tasks=release_check.tasks(now))))
        (filled / "ab-rel.json").write_text(json.dumps([dict(job="j")]))
        self.assertIn("the model has run on these tasks (rel)", self.cli("replace", order[2], "why", code=1))
        (filled / "ab-rel.json").unlink()
        self.assertIn(f"replaced by {order[3]}", self.cli("replace", order[2], "why"))  # and never by one that is gone


class Oracle(Datasets):
    def setUp(self):
        super().setUp()
        (self.lab / "bin").mkdir()
        (self.lab / "bin/harbor").write_text(HARBOR)
        (self.lab / "bin/harbor").chmod(0o755)
        for p in (mock.patch.dict(os.environ, PATH=f"{self.lab}/bin:{os.environ['PATH']}"), mock.patch.object(ab, "other_harbor", lambda: False), mock.patch.object(ab, "no_room", lambda lab: None)):
            p.start()
            self.addCleanup(p.stop)
        self.cli("draw", COMMIT)
        self.tasks = release_check.tasks(release_check.drawn(self.lab))
        (self.lab / "oracle.json").write_text("{}")

    def ran(self):
        return [json.loads(x) for x in (self.lab / "oracle.jsonl").read_text().splitlines()]

    def test_it_says_who_passes_and_nothing_of_the_solution(self):
        fails, crashed, dead = self.tasks[0], self.tasks[4], self.tasks[5]
        (self.lab / "oracle.json").write_text(json.dumps({fails: 0, crashed: SWEBENCH_CRASH, dead: None}))
        text = self.cli("oracle", "rel", code=1)
        said = release_check.drawn(self.lab)["oracle"]
        self.assertEqual({t: said.pop(t) for t in (fails, crashed, dead)}, {fails: "fails", crashed: "no verdict: the grader did not run", dead: "no verdict: RuntimeError"})
        self.assertEqual((len(said), set(said.values())), (11, {"passes"}))
        self.assertEqual(len(text.splitlines()), 14)
        self.assertNotIn("THE", text)
        (self.lab / "oracle.json").write_text("{}")
        self.assertIn(f"{fails}: passes (jobs/oracle-rel-{fails}-2)", self.cli("oracle", "rel"))  # again: those three alone
        self.assertEqual([x[1] for x in self.ran()[14:]], [fails, crashed, dead])

    def test_the_environment_is_the_agents(self):
        self.cli("oracle", "rel", self.tasks[0], self.tasks[4])
        (_, _, tb4, keeps), (_, _, ml, strips) = self.ran()
        for argv, task in ((tb4, self.tasks[0]), (ml, self.tasks[4])):
            want = board_setup.harbor_args(self.lab, task)
            self.assertIn(" ".join(want), " ".join(argv))
        self.assertEqual((keeps, strips), ("keep", "/testbed"))

    def test_it_stays_away_from_a_running_batch(self):
        with mock.patch.object(ab, "other_harbor", lambda: True):
            self.assertIn("another harbor run is alive", self.cli("oracle", "rel", code=1))
        with open(self.lab / "jobs/wide10.lock", "a") as f:
            release_check.fcntl.flock(f, release_check.fcntl.LOCK_EX)
            self.assertIn("another batch owns the model slot", self.cli("oracle", "rel", code=1))
        self.assertFalse((self.lab / "oracle.jsonl").exists())


class Harbor(Datasets):
    def test_time_network_and_grader_of_each(self):
        tb4, ml = "ks-solver-cpp", "redis__redis-11734"
        self.assertEqual([board_setup.kind(t) for t in (tb4, ml, "x")], ["tb4", "ml", "tb"])
        args = {t: " ".join(board_setup.harbor_args(self.lab, t, "10.0.0.9")) for t in (tb4, ml)}
        self.assertIn("--timeout-multiplier 1 --environment-build-timeout-multiplier 3 --cpus limit --override-cpus 8 --memory limit --override-memory-mb 8192", args[tb4])
        self.assertIn("gateway-net.yaml", args[tb4])
        self.assertNotIn("--allow-agent-host", args[tb4])
        self.assertIn("--timeout-multiplier 2.5 ", args[ml])
        self.assertRegex(args[ml], r"--verifier-env UV_PYTHON=3\.13 --extra-docker-compose \S+/offline-net\.yaml --allow-agent-host 10\.0\.0\.9$")
        self.assertEqual([board_setup.history(self.lab, t) for t in (tb4, ml)], ["keep", "/testbed"])
        self.assertEqual(board_setup.images(tb4), ["a:env@sha256:1", "a:grader@sha256:2"])
        self.assertEqual(board_setup.images(ml), ["swebench/made.up:latest"])

    def test_a_dataset_that_is_not_the_pinned_one_is_refused(self):
        self.assertEqual(board_setup.unpinned(["ks-solver-cpp", "redis__redis-11734"]), [])
        with mock.patch.dict(board_setup.DATASETS, tb4=board_setup.DATASETS["tb4"]._replace(pin="0" * 40)):
            self.assertEqual(board_setup.unpinned(["ks-solver-cpp", "redis__redis-11734"]), ["cache/tb4 is not the pinned one (scripts/board_setup.py prepare tb4)"])

    def test_the_other_checkout_is_wanted_only_for_its_tasks(self):
        with mock.patch.object(ab.shutil, "which", lambda name: None):
            self.assertEqual(ab.unpinned(self.lab, data=False), ["harbor is not on PATH"])
            self.assertEqual(len(ab.unpinned(self.lab)), 2)

    def test_the_history_goes_where_the_repository_is(self):
        repo = self.lab / "testbed"
        repo.mkdir()
        (repo / "a").write_text("1")
        base = committed(repo)
        git = lambda *args: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@localhost", "-c", "commit.gpgsign=false", "-C", str(repo), *args], capture_output=True, text=True)
        git("checkout", "-qb", "later")
        git("commit", "-qm", "the fix", "--allow-empty")
        fix = git("rev-parse", "HEAD").stdout.strip()
        git("tag", "v2")
        git("checkout", "-q", base)
        with mock.patch.dict(os.environ, HOME=str(self.lab)):
            subprocess.run(["bash", "-c", board_setup.STRIP.replace("@REPO@", str(repo))], check=True, capture_output=True)
        self.assertNotEqual(git("cat-file", "-e", fix).returncode, 0)
        self.assertEqual(git("cat-file", "-e", base).returncode, 0)


class Prepare(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_the_archive_becomes_the_same_commit_everywhere(self):
        for name, text in (("t/task.toml", TOML["tb4"]), ("t/tests/data.csv", "1\r\n"), ("t/solution/solve.sh", "true"), ("t/.gitignore", "*.csv\n")):
            (self.dir / "tasks" / name).parent.mkdir(parents=True, exist_ok=True)
            (self.dir / "tasks" / name).write_bytes(text.encode())
        with tarfile.open(self.dir / "a.tar.gz", "w:gz") as t:
            t.add(self.dir / "tasks", "tasks")
        sha, url, got = hashlib.sha256((self.dir / "a.tar.gz").read_bytes()).hexdigest(), (self.dir / "a.tar.gz").as_uri(), []
        (self.dir / "git").write_text("[core]\n\tautocrlf = true\n[init]\n\tdefaultBranch = other\n[user]\n\tname = x\n")
        for i, change in enumerate(({}, dict(GIT_CONFIG_GLOBAL=str(self.dir / "git"), TZ="Asia/Tokyo"))):
            with mock.patch.multiple(board_setup, TB4=self.dir / f"out{i}/tb4", TB4_URL=url, TB4_SHA256=sha), mock.patch.dict(os.environ, change):
                got += [board_setup.prepare("tb4"), board_setup.prepare("tb4")]  # the second time there is nothing to do
        self.assertEqual(len(set(got)), 1)
        task = self.dir / "out0/tb4/tasks/t"
        self.assertEqual(((task / "tests/data.csv").read_bytes(), hidden.incomplete(task)), (b"1\r\n", None))
        (task / "tests/data.csv").unlink()  # a file that the task's own .gitignore names is missed all the same
        self.assertIsNotNone(hidden.incomplete(task))
        with mock.patch.multiple(board_setup, TB4=self.dir / "bad/tb4", TB4_URL=url), self.assertRaisesRegex(ValueError, f"has the SHA-256 {sha}, not c8bc0fea"):
            board_setup.prepare("tb4")
        self.assertEqual(list((self.dir / "bad").iterdir()), [])  # nothing half made

    def test_the_folder_of_the_other_repository(self):
        task = self.dir / "many" / board_setup.ML_PATH / "a__b-1"
        for name, text in (("task.toml", TOML["ml"]), ("tests/config.json", "{}")):
            (task / name).parent.mkdir(parents=True, exist_ok=True)
            (task / name).write_text(text)
        (self.dir / "many/datasets/other").mkdir()
        (self.dir / "many/datasets/other/x").touch()
        at = committed(self.dir / "many")
        with mock.patch.multiple(board_setup, ML=self.dir / "ml", ML_URL=(self.dir / "many").as_uri(), ML_COMMIT=at):
            board_setup.prepare("ml")
        self.assertEqual([p.name for p in (self.dir / "ml").iterdir() if p.name != ".git"], ["tasks"])
        text = (self.dir / "ml/tasks/a__b-1/task.toml").read_text()
        self.assertIn('[agent]\nnetwork_mode = "no-network"\n', text)
        self.assertIn('[verifier]\nnetwork_mode = "public"\n', text)


class Grader(TestCase):
    def test_a_crash_of_the_grader_is_no_verdict(self):
        with tempfile.TemporaryDirectory() as tmp:
            trial = Path(tmp)
            (trial / "verifier").mkdir()

            def never(name, text):
                (trial / "result.json").write_text(json.dumps(dict(task_name=name)))
                (trial / "verifier/test-stdout.txt").write_text(text)
                return score.verifier_never_ran(trial)
            for text in (SWEBENCH_CRASH, "test.sh: line 3: uv: command not found\n", "Traceback (most recent call last):\n  File \"/x/parser.py\", line 9, in <module>\nKeyError: 1\n", "ModuleNotFoundError: No module named 'swebench'\n",
                         "error: Failed to fetch: `https://pypi.org/simple/swebench/`\n"):
                self.assertTrue(never("jqlang__jq-2650", text), text)
            for text in ("3 tests failed\n", "curl: (7) Failed to connect\n", "Traceback (most recent call last):\n  File \"tests/run-tests.py\", line 3\n",
                         "/x/site-packages/swebench/harness/run_evaluation.py:270: SyntaxWarning: 'return' in a 'finally' block\n"):
                self.assertFalse(never("micropython__micropython-1", text), text)
            self.assertTrue(never("terminal-bench/ks-solver-cpp", "curl: (28) timeout"))
            self.assertFalse(never("datacurve/x", SWEBENCH_CRASH))


class Hidden(TestCase):
    def test_a_patch_inside_a_json_file_is_recognised(self):
        """SWE-bench keeps the fix and the names of the tests in one line of JSON."""
        fix = "+\tif (quill_count == 0)\n+\t\treturn 7319;\n"
        with tempfile.TemporaryDirectory() as tmp:
            task, grader = Path(tmp) / "tasks/t", Path(tmp) / "verifier"
            (task / "tests").mkdir(parents=True)
            grader.mkdir()
            (task / "instruction.md").write_text("Fix it.\n")
            (task / "tests/config.json").write_text(json.dumps(dict(patch=fix, FAIL_TO_PASS=json.dumps(["feather sums/zero"]))))
            committed(Path(tmp))
            (grader / "reward.txt").write_text("0")
            shown = hidden.Guard(task, grader)
        self.assertEqual(shown.blind, "")
        for text in ("if (quill_count == 0)\n    return 7319;", "quill_count == 0)\n return 73", "feather sums/zero"):
            self.assertEqual(shown.say(text), hidden.LEFT_OUT, text)
        self.assertEqual(shown.say("make: nothing to be done"), "make: nothing to be done")


class Words(Datasets):
    def rules(self):
        self.cli("draw", COMMIT)
        draw = release_check.drawn(self.lab)
        draw["oracle"] = dict.fromkeys(release_check.tasks(draw)[1:], "passes")
        return " ".join(versus.check_rules(release_check.tasks(draw), draw, {}, ["awl: its settings"])["text"]), draw

    def test_the_rules_say_what_holds_for_each_part(self):
        text, draw = self.rules()
        for part in (COMMIT, "on Terminal-Bench 4.1 each task's own time limits, not stretched, on SWE-bench Multilingual 1.0 2.5 times each task's time limits",
                     "4 of terminal-bench-4.1, 2 of swebench-multilingual in c, 2", f"those of 13 of the 14 tasks had been seen to pass here. Not of {release_check.tasks(draw)[0]}."):
            self.assertIn(part, text)
        for word in ("Pi", "DeepSWE", "board's", "strict score"):
            self.assertNotRegex(text, rf"\b{word}\b")

    def test_a_list_picked_by_hand_is_told_the_truth_too(self):
        text = " ".join(versus.board_rules(["ks-solver-cpp"], 1, ["awl"], "causes")["text"])
        self.assertIn("named in any request, each task's own time limits, not stretched.", text)
        self.assertNotIn("Localhost on Terminal-Bench", text)

    def test_the_page_counts_and_compares_nothing(self):
        row = dict(status="scored", passed=1, agent_s=600, seconds=300, tokens=5, calls=2, reason=None, job="j", setup="local-llm")
        rows = [dict(row, task="a"), dict(row, task="b", passed=0, status="timeout"), dict(row, task="c", passed=None, status="infra", reason="the verifier did not run")]
        text = index.check_text(rows, "tb4", ["a", "b", "c", "d"])
        self.assertIn("## Terminal-Bench 4.1, awl: 1 of 4 solved", text)
        for line in ("| a | yes | 10.0 |", "| b | no, its time ran out |", "| c | no verdict: the verifier did not run |", "| d | not run yet |"):
            self.assertIn(line, text)
        self.assertNotIn("%", text)
