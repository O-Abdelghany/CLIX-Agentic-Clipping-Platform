"""Debug page: it reads every stage's saved files (built here by the real stages with fake models),
puts the two architectures and the scorer options side by side, and never crashes on missing
files. The page server is checked over real HTTP on a free local port."""

import csv
import json
import threading
import unittest
import urllib.error
import urllib.request

from app.checker.run import run_stage3
from app.debug.collect import agreement, collect, compare_archs, overlap
from app.debug.server import make_server, page_html
from app.direct.run import run_direct
from app.edit.run import run_edit_plan
from tests.helpers import FakeModel, FixtureCopy


def ok_check(payoff="S0006"):
    v = {"ok": True, "reason": None}
    return {"topic_clear_early": v, "makes_sense_alone": v, "ends_on_payoff": v,
            "hook_one_reading": v, "payoff_id": payoff, "fix": None}


class DebugPageTests(unittest.TestCase):
    def setUp(self):
        self.fx = FixtureCopy()
        self.addCleanup(self.fx.cleanup)
        self.ep = self.fx.episode
        self.eid = self.fx.read("episode.json")["episode_id"]

    def write_scores(self, option, rows):
        path = self.ep / "stage3" / "scorer" / f"{option}_scores.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["ep", "start", "end", "score"])
            w.writerows([self.eid, *r] for r in rows)
        return path

    def run_all_stages(self):
        scores = self.write_scores("trained", [(0, 60, 0.8)])
        self.write_scores("fewshot", [(0, 60, 0.3), (10, 50, 0.9)])
        run_stage3(self.ep, scores, cold_open=False,
                   builder_ask=FakeModel({"BoundsAnswer": [{"start_id": "S0001", "end_id": "S0006",
                                                            "reason": "قصة كاملة"}]}),
                   checker_ask=FakeModel({"CheckAnswer": [ok_check()]}))
        found = {"start_id": "S0001", "end_id": "S0006", "cold_open_id": None, "reason": "x"}
        run_direct(self.ep, finder_ask=FakeModel({"DirectAnswer": [{"clips": [found]}]}),
                   checker_ask=FakeModel({"CheckAnswer": [ok_check()]}))
        for arch in ("scorer", "direct"):
            run_edit_plan(self.ep, arch, title=False)

    def test_empty_episode_is_shown_not_crashed(self):
        d = collect(self.ep, replay_dir=self.ep / "none")
        self.assertEqual(d["options"], [])
        self.assertFalse(d["archs"]["scorer"]["present"])
        page = page_html(d)
        self.assertIn("Not run yet", page)
        self.assertIn("No scorer scores yet", page)

    def test_every_stage_and_both_architectures_side_by_side(self):
        self.run_all_stages()
        d = collect(self.ep, replay_dir=self.ep / "none")
        self.assertEqual([o["name"] for o in d["options"]], ["fewshot", "trained"])
        self.assertEqual(d["options"][0]["top"][0]["score"], 0.9)  # best first
        self.assertTrue(d["options"][0]["top"][0]["text"])  # transcript of the window
        for arch in ("scorer", "direct"):
            info = d["archs"][arch]
            self.assertEqual(info["counts"], {"accepted": 1})
            self.assertEqual(len(info["calls"]), 2)  # builder/finder + checker files
            self.assertEqual(info["items"][0]["rounds"][0]["lines"][0]["id"], "S0001")
            self.assertEqual(len(d["later"][arch]["plans"]), 1)
        self.assertEqual(len(d["pairs"]), 1)  # the same moment, one row
        self.assertIsNotNone(d["pairs"][0]["scorer"])
        self.assertIsNotNone(d["pairs"][0]["direct"])
        page = page_html(d)
        self.assertIn("قصة كاملة", page)  # Arabic kept as text
        self.assertIn("/calls?p=stage3/builder/model_calls.json", page)
        self.assertIn("/calls?p=stage3/direct/finder/model_calls.json", page)

    def test_overlap_agreement_and_pairing(self):
        self.assertAlmostEqual(overlap((0, 60), (30, 90)), 0.5)
        self.assertEqual(overlap((0, 10), (20, 30)), 0.0)
        opts = [{"name": "a", "top": [{"start": 0, "end": 60}, {"start": 100, "end": 160}]},
                {"name": "b", "top": [{"start": 10, "end": 70}]}]
        self.assertEqual(agreement(opts), [{"a": "a", "b": "b", "shared": 1, "of": 1}])
        rows = compare_archs([{"start": 0, "end": 60}], [{"start": 500, "end": 560}])
        self.assertEqual(len(rows), 2)  # different moments stay on separate rows

    def test_server_pages_and_files_stay_inside_the_episode(self):
        self.run_all_stages()
        server = make_server(self.ep, port=0, replay_dir=self.ep / "none")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_address[1]}"

        def get(path):
            with urllib.request.urlopen(base + path) as r:
                return r.status, r.read().decode("utf-8")

        self.assertIn("Stage 3: architecture 1 vs 2", get("/")[1])
        self.assertIn("Prompt (input)", get("/calls?p=stage3/checker/model_calls.json")[1])
        self.assertIn("S0001", get("/transcript")[1])
        status, body = get("/file?p=stage3/clips.json")
        self.assertEqual(json.loads(body)["clips"][0]["start_id"], "S0001")
        with self.assertRaises(urllib.error.HTTPError) as err:
            get("/file?p=../../outside.json")
        self.assertEqual(err.exception.code, 404)


if __name__ == "__main__":
    unittest.main()
