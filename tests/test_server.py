"""What the rules and scores.md say of the model server: the engine's real arguments, and no key and no private path."""
import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import server
import versus

ARGS = ("--model /models/weights.gguf --model-draft=/models/draft/dflash.gguf --spec-type draft-dflash2 --spec-draft-n-max 15 -ctk q8_0 --cache-type-v q8_0 -c 262144 -np 1 "
        "--temp 1.0 --top-p 0.95 --top-k 64 --jinja --api-key sk-very-secret --ssl-key-file /srv/private/tls.key --alias /srv/private/alias")
MOUNTS = "/srv/private/store/Muse-Glimmer-1.5-30B-UD-Q4_K_XL.gguf -> /models/weights.gguf\n/srv/private/store/drafts -> /models/draft"
NEW = f"{ARGS} /srv/private/store/Muse-Glimmer-1.5-30B-UD-Q4_K_XL.gguf /srv/private/store/drafts \n{MOUNTS}\n"
OLD = NEW.splitlines()[0] + "\n"  # as 7c9be98 saved it


class Server(TestCase):
    def test_the_arguments_in_words(self):
        said = server.told(NEW)
        for part in ("model file Muse-Glimmer-1.5-30B-UD-Q4_K_XL.gguf;", "speculative draft model dflash.gguf (draft-dflash2; up to 15 tokens ahead)", "keys q8_0, values q8_0",
                     "the draft's keys not named, so the engine's default", "context 262144 tokens over 1 slot;", "temperature 1.0, top_p 0.95, top_k 64, min_p not named, so the engine's default"):
            self.assertIn(part, said)

    def test_other_engines_are_told_as_they_are(self):
        """Nothing here is a fixed text."""
        said = server.told("sh -c /app/llama-server -hf some/Repo-GGUF:Q8_0 -c 4096 -c 8192 --temp 0.2")
        for part in ("model file some/Repo-GGUF:Q8_0", "speculative draft model none named", "keys not named, so the engine's default", "context 8192 tokens", "temperature 0.2", "top_k not named"):
            self.assertIn(part, said)
        self.assertNotIn("draft's keys", said)

    def test_a_record_from_7c9be98_is_read(self):
        said = server.told(OLD)
        self.assertIn("model file weights.gguf (also mounted: Muse-Glimmer-1.5-30B-UD-Q4_K_XL.gguf)", said)
        self.assertIn("draft-dflash2", said)

    def test_no_key_and_no_private_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            for text in (NEW, OLD, NEW.replace("--top-k 64", "--top-k sk-very-secret").replace("-ctk q8_0", "-ctk /srv/private/x"), "-m sk-very-secret --api-key=sk-very-secret"):
                file = Path(tmp) / "server.txt"
                file.write_text(text)
                rules = " ".join(versus.board_rules(["x"], 1, ["awl", "pi"], engine=file)["text"])
                for said in (rules, server.section({"run": file})):
                    self.assertNotIn("very-secret", said)
                    self.assertNotIn("/srv", said)
                    self.assertNotIn("private", said)

    def test_the_rules_and_the_scores_say_both_sides(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "server.txt"
            file.write_text(NEW)
            rules, scores = " ".join(versus.board_rules(["x"], 1, ["pi"], engine=file)["text"]), server.section({"a": file, "b": Path(tmp) / "gone"})
            for said in (rules, scores):
                self.assertIn(server.told(NEW), said)
                self.assertIn("name no top_k, no draft model and no key-value cache type. What its server really ran with for these three is not known to us", said)
            self.assertIn("Here (b): the engine's arguments were not recorded", scores)
            self.assertIn(server.UNREAD, " ".join(versus.board_rules(["x"], 1, ["pi"])["text"]))

    def test_the_same_arguments_are_compared_option_by_option(self):
        base = "/app/llama-server -b 2048 -ub 512 --temp 1.0 --jinja -c 262144 -fa on -m a.gguf -md b.gguf --lora x --lora y --api-key k"
        change = lambda pair: base.replace(*pair)
        same = {"written with =": change(("--temp 1.0", "--temp=1.0")), "a number in other digits": change(("--temp 1.0", "--temp 1")), "another name of the option": change(("-c 262144", "--ctx-size 262144")),
                "another order": "/app/llama-server --temp 1.0 -ub 512 -b 2048 -c 262144 --jinja -md b.gguf -m a.gguf -fa on --api-key k --lora x --lora y",
                "a value that a later one replaces": change(("--jinja", "--jinja --temp 0.2")).replace("--temp 1.0", "--temp 0.3", 1).replace("--temp 0.2", "--temp 0.2 --temp 1.0"),
                "another key": change(("--api-key k", "--api-key=other"))}
        for what, text in same.items():
            with self.subTest(what):
                self.assertIsNone(server.other(text, {}, base))
                self.assertIsNone(server.other(base, {}, text))
        other = {"swapped sizes": change(("-b 2048 -ub 512", "-b 512 -ub 2048")), "swapped models": change(("-m a.gguf -md b.gguf", "-m b.gguf -md a.gguf")), "another number": change(("--temp 1.0", "--temp 1.01")),
                 "a missing switch": change((" --jinja", "")), "one more": base + " --mlock", "another order where it counts": change(("--lora x --lora y", "--lora y --lora x")), "another program": change(("/app/llama-server", "/app/other"))}
        for what, text in other.items():
            with self.subTest(what):
                self.assertIn("than during the trials so far", server.other(text, {}, base) or "")
                self.assertIn("than during the trials so far", server.other(base, {}, text) or "")

    def test_the_order_of_the_mounted_files_is_not_the_engines(self):
        a, b = "/srv/m.gguf", "/srv/d"
        first, then = f"--temp 1.0 --jinja {a} {b} \n{a} -> /m.gguf\n{b} -> /d\n", f"--temp 1.0 --jinja {b} {a} \n{b} -> /d\n{a} -> /m.gguf\n"
        self.assertIsNone(server.other(first, {}, then))
        for changed in (then.replace("/srv/d", "/srv/e"), first.replace("-> /d", "-> /x").replace("-> /m.gguf", "-> /d").replace("-> /x", "-> /m.gguf")):
            self.assertIn("than during", server.other(first, {}, changed) or "")

    def test_the_rules_hold_for_the_same_settings_in_other_words(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "server.txt"
            file.write_text(NEW)
            exp = dict(rules=versus.board_rules(["x"], 1, ["pi"], engine=file))
            self.assertIsNone(server.other(NEW.replace("--temp 1.0", "--temp=1"), exp, NEW))
            self.assertIn("than the rules", server.other(NEW.replace("--temp 1.0", "--temp=1.1"), exp))

    def test_a_context_of_0_is_the_models_own(self):
        for text in ("-c 0 -np 1", "--ctx-size=0 -np 1"):
            self.assertIn("context the model's own size (the engine was given 0) over 1 slot;", server.told(text))
            self.assertNotIn("0 tokens", server.told(text))

    def test_another_server_does_not_go_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "server.txt"
            file.write_text(NEW)
            exp, changed = dict(rules=versus.board_rules(["x"], 1, ["pi"], engine=file)), NEW.replace("-ctk q8_0", "-ctk f16")
            self.assertIsNone(server.other(NEW, exp, NEW))
            self.assertIn("than the rules", server.other(changed, exp))
            self.assertIn("than during the trials so far", server.other(changed, {}, OLD))
            self.assertIsNone(server.other(NEW.replace("sk-very-secret", "(removed)"), {}, OLD))
            for name, text in (("new", changed), ("old", OLD), ("exp", json.dumps(exp))):
                (Path(tmp) / name).write_text(text)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(server.main(["same", f"{tmp}/new", f"{tmp}/exp", f"{tmp}/old"]), 1)
