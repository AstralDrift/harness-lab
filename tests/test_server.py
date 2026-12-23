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
