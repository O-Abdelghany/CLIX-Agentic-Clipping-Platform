"""The whole of Stage 2 on the synthetic fixture, with a fake model."""

import json
import unittest

from app.stage2.run import run_stage2
from tests.helpers import FakeModel, FixtureCopy

PASS1 = {"segments": [
    {"start_id": "S0001", "end_id": "S0003", "title": "First startup", "summary": "Tawseel began.",
     "thread": "Tawseel", "kind": "main"},
    {"start_id": "S0004", "end_id": "S0006", "title": "Why it failed", "summary": "Lost money.",
     "thread": "Tawseel", "kind": "main"}],
    "entities": [{"name": "كريم", "first_mention_id": "S0002", "intro": "co-founder"}],
    "episode_summary": "A founder's first startup."}

PASS2_SEG2 = {"ad": False, "moments": [{
    "type": "story", "start_id": "S0005", "end_id": "S0006", "complete": True,
    "parts": {"setup": {"start_id": "S0005", "end_id": "S0005"}, "point": None,
              "landing": {"start_id": "S0006", "end_id": "S0006"}},
    "hook_candidates": [{"sentence_id": "S0005", "why": "dramatic", "makes_sense_alone": True,
                         "gives_away_answer": True}],
    "value": "Do not grow a business that loses money per order.",
    "needs_context": [{"phrase": "الفلوس", "sentence_id": "S0005", "points_to": None}]}],
    "unresolved_references": [{"ref_id": "R1", "phrase": "الفلوس", "sentence_id": "S0005"}]}


def pass2(prompt):
    return PASS2_SEG2 if "THIS SEGMENT: SEG02 " in prompt else {"ad": False}


class RunStage2Tests(unittest.TestCase):
    def setUp(self):
        self.fx = FixtureCopy()

    def tearDown(self):
        self.fx.cleanup()

    def test_full_run_writes_episode_map(self):
        fake = FakeModel({"Pass1Output": [PASS1], "Pass2Output": [pass2] * 4,
                          "Pass3Output": [{"links": [
                              {"type": "refers_to", "source_id": "S0005", "target_id": "S0002",
                               "ref_id": "SEG02-R1", "confidence": 0.7},
                              {"type": "continues", "source_segment": "SEG01", "target_segment": "SEG02",
                               "confidence": 0.9}]}]})
        folder, errors = run_stage2(self.fx.episode, ask=fake)
        self.assertEqual(errors, [])
        index = json.loads((folder / "index.json").read_text(encoding="utf-8"))
        self.assertEqual([s["id"] for s in index["segments"]], ["SEG01", "SEG02"])
        self.assertEqual(index["segments"][1]["moments"], ["SEG02-M01"])
        seg2 = json.loads((folder / "segments" / "SEG02.json").read_text(encoding="utf-8"))
        self.assertEqual(seg2["moments"][0]["needs_context"][0]["points_to"], "S0002")
        self.assertIn("كريم", (folder / "entities.json").read_text(encoding="utf-8"))
        self.assertEqual(len(json.loads((folder / "links.json").read_text(encoding="utf-8"))), 2)

    def test_bad_stage1_stops_before_model_calls(self):
        (self.fx.stage1 / "voice.json").unlink()
        fake = FakeModel({})
        folder, errors = run_stage2(self.fx.episode, ask=fake)
        self.assertEqual(fake.prompts, [])
        self.assertTrue(errors)
        self.assertTrue((folder / "errors.json").is_file())


if __name__ == "__main__":
    unittest.main()
