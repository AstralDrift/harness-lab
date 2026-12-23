import re
import sys
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from deepswe_sample import draw
from score import read_list

META = {"g1": ("go", "r1"), "g2": ("go", "r2"), "g3": ("go", "r3"), "g4": ("go", "r1"), "p1": ("python", "r4"), "p2": ("python", "r5"),
        "t1": ("typescript", "r6"), "t2": ("typescript", "r7"), "r1": ("rust", "r8"), "j1": ("javascript", "r9"), "j2": ("javascript", "r1")}
FACTS = {t: (0.8, rate, 1000) for t, rate in dict(g1=.9, g2=.8, g3=.3, g4=.2, p1=.6, p2=.4, t1=.6, t2=.4, r1=.5, j1=.5, j2=.5).items()}


class Sample(TestCase):
    def test_draw(self):
        got = draw(FACTS, META, seed="s")
        self.assertEqual([(x[1], x[2]) for x in got], [("go", "easier"), ("go", "harder"), ("python", "easier"), ("python", "harder"),
                                                      ("typescript", "easier"), ("typescript", "harder"), ("rust", "any"), ("javascript", "any")])
        self.assertIn(got[0][0], ("g1", "g2"))
        self.assertIn(got[1][0], ("g3", "g4"))
        self.assertEqual([x[0] for x in got[2:7]], ["p1", "p2", "t1", "t2", "r1"])
        self.assertEqual(len({META[x[0]][1] for x in got}), 8)  # one task per repository

    def test_limits(self):
        slow = dict(FACTS, p1=(0.8, .6, 3601), t1=(0.35, .6, 1000))
        names = [x[0] for x in draw(slow, META, too_big=("j1",), seed="s")]
        self.assertEqual([t for t in ("p1", "t1", "j1") if t in names], [])

    def test_frozen_list(self):
        tasks = read_list(ROOT / "tasks/deepswe-sample.txt")
        self.assertEqual((len(tasks), tasks[0], tasks[-1]), (8, "task-task-graph-export", "testem-per-launcher-reports"))


class Offline(TestCase):
    def test_overlay_leaves_main_to_the_egress_sidecar(self):
        text = (ROOT / "compose/offline-net.yaml.in").read_text()
        # Harbor takes a service with networks of its own out of its egress control. That must never be `main`.
        self.assertEqual(re.findall(r"^  ([\w-]+):$", text.split("\nnetworks:")[0], re.M), ["harbor-docker-egress-control-sidecar"])

    def test_the_stage_uses_that_overlay_and_allows_only_the_proxy(self):
        text = (ROOT / "scripts/light.sh").read_text()
        block = text.split("if [[ $stage == deepswe-sample ]]; then")[1].split("\nfi")[0]
        self.assertIn('place=(--extra-docker-compose "$PWD/cache/offline-net.yaml" --allow-agent-host "$HLAB_PROXY_IP")', block)
        self.assertEqual(text.count("--allow-agent-host"), 1)
