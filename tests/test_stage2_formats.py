"""Step 3: pass output formats and code ID checks.

Known answers come from the worked example (the Tawseel story) in
MDs/CLIX Stage 2 Video understanding.md.
"""

import copy
import unittest

from pydantic import ValidationError

from app.schemas.stage2 import Pass1Output, Pass2Output, Pass3Output
from app.stage2.validate import validate_pass1, validate_pass2, validate_pass3

# A small pretend episode: only the sentences of the worked example.
SENTENCE_IDS = [f"S{n:04d}" for n in range(38, 48)] + [f"S{n:04d}" for n in range(408, 420)]
EVENT_IDS = ["E0011", "E0102", "E0103", "E0104"]
SEGMENT_IDS = ["SEG02", "SEG10", "SEG11"]

PASS1 = {
    "segments": [
        {"start_id": "S0038", "end_id": "S0047", "title": "The guest's first startup",
         "summary": "Tawseel started with one motorbike.", "thread": "Tawseel", "kind": "main"},
        {"start_id": "S0408", "end_id": "S0409", "title": "Sponsor read",
         "summary": "An ad for PayNow.", "thread": None, "kind": "ad"},
        {"start_id": "S0410", "end_id": "S0419", "title": "Why Tawseel failed",
         "summary": "Each delivery lost money.", "thread": "Tawseel", "kind": "main"},
    ],
    "entities": [
        {"name": "Tawseel", "first_mention_id": "S0041", "intro": "Delivery app started in 2019"},
        {"name": "Karim", "first_mention_id": "S0041", "intro": "Co-founder"},
    ],
    "episode_summary": "A founder talks about his first startup.",
}

PASS2 = {
    "ad": False,
    "questions": [
        {"question_id": "S0411", "answer_start_id": "S0412", "answer_end_id": "S0417"},
        {"question_id": "S0415", "answer_start_id": "S0416", "answer_end_id": "S0416"},
    ],
    "moments": [{
        "type": "story", "start_id": "S0411", "end_id": "S0417",
        "parts": {"setup": {"start_id": "S0411", "end_id": "S0412"},
                  "point": {"start_id": "S0413", "end_id": "S0416"},
                  "landing": {"start_id": "S0417", "end_id": "S0417"}},
        "complete": True, "cut_at_start": False, "cut_at_end": False,
        "hook_candidates": [
            {"sentence_id": "S0415", "why": "Surprising", "makes_sense_alone": True,
             "gives_away_answer": False}],
        "value": "Growing a business that loses money on every order makes losses bigger.",
        "needs_context": [
            {"phrase": "that company with the motorbike", "sentence_id": "S0411", "points_to": None},
            {"phrase": "Karim", "sentence_id": "S0416", "points_to": "S0041"}],
        "reactions": [
            {"type": "challenge", "who": "SPK1", "sentence_id": "S0415", "trigger_ids": ["S0414"]},
            {"type": "laughter", "who": "SPK1", "event_id": "E0103", "trigger_ids": ["S0416"]},
            {"type": "laughter", "who": "SPK2", "event_id": "E0104", "trigger_ids": ["S0416"]}],
        "confidence": 0.85,
    }],
    "unresolved_references": [
        {"ref_id": "R1", "phrase": "that company with the motorbike", "sentence_id": "S0411"}],
}

PASS3 = {"links": [
    {"type": "refers_to", "source_id": "S0411", "target_id": "S0041", "ref_id": "R1", "confidence": 0.9},
    {"type": "sets_up", "source_id": "S0045", "target_id": "S0411", "confidence": 0.8},
    {"type": "continues", "source_segment": "SEG02", "target_segment": "SEG11", "confidence": 0.85},
]}


def ids(problems):
    return {p.item_id for p in problems}


class NullAsEmptyTests(unittest.TestCase):
    """Models often write null for an empty list; treat it as empty, not as an error."""

    def test_null_lists_become_empty(self):
        self.assertEqual(Pass3Output.model_validate({"links": None}).links, [])
        self.assertEqual(Pass2Output.model_validate({"ad": False, "questions": None}).questions, [])
        self.assertEqual(Pass1Output.model_validate({"segments": [], "entities": None}).entities, [])
        raw = copy.deepcopy(PASS2)
        raw["moments"][0]["parts"] = None
        raw["moments"][0]["reactions"][0]["trigger_ids"] = None
        out = Pass2Output.model_validate(raw)
        self.assertIsNone(out.moments[0].parts.setup)
        self.assertEqual(out.moments[0].reactions[0].trigger_ids, [])

    def test_confidence_out_of_range_rejected(self):
        raw = copy.deepcopy(PASS3)
        raw["links"][0]["confidence"] = 7
        with self.assertRaises(ValidationError):
            Pass3Output.model_validate(raw)


class Pass1Tests(unittest.TestCase):
    def check(self, change=None):
        raw = copy.deepcopy(PASS1)
        if change:
            change(raw)
        return validate_pass1(Pass1Output.model_validate(raw), SENTENCE_IDS)

    def test_worked_example_valid(self):
        self.assertEqual(self.check(), [])
        self.assertEqual(validate_pass2(Pass2Output.model_validate(PASS2), SENTENCE_IDS, EVENT_IDS), [])
        self.assertEqual(validate_pass3(Pass3Output.model_validate(PASS3), SENTENCE_IDS, SEGMENT_IDS), [])

    def test_unknown_sentence_id(self):
        self.assertIn("S9999", ids(self.check(lambda r: r["entities"][0].update(first_mention_id="S9999"))))

    def test_segments_gap(self):
        problems = self.check(lambda r: r["segments"][2].update(start_id="S0411"))
        self.assertIn("S0410", ids(problems))

    def test_segments_overlap(self):
        problems = self.check(lambda r: r["segments"][1].update(end_id="S0410"))
        self.assertIn("S0410", ids(problems))

    def test_segments_do_not_cover_end(self):
        problems = self.check(lambda r: r["segments"][2].update(end_id="S0418"))
        self.assertIn("S0419", ids(problems))

    def test_segment_end_before_start(self):
        problems = self.check(lambda r: r["segments"][0].update(start_id="S0047", end_id="S0038"))
        self.assertTrue(problems)

    def test_bad_kind_rejected(self):
        raw = copy.deepcopy(PASS1)
        raw["segments"][0]["kind"] = "story"
        with self.assertRaises(ValidationError):
            Pass1Output.model_validate(raw)


class Pass2Tests(unittest.TestCase):
    def check(self, change):
        raw = copy.deepcopy(PASS2)
        change(raw)
        return validate_pass2(Pass2Output.model_validate(raw), SENTENCE_IDS, EVENT_IDS)

    def test_parts_out_of_order(self):
        def swap(r):
            parts = r["moments"][0]["parts"]
            parts["setup"], parts["landing"] = parts["landing"], parts["setup"]
        self.assertTrue(self.check(swap))

    def test_part_outside_moment(self):
        problems = self.check(lambda r: r["moments"][0]["parts"]["landing"].update(end_id="S0419"))
        self.assertIn("S0419", ids(problems))

    def test_parts_all_null_ok(self):
        def nulls(r):
            r["moments"][0]["parts"] = {"setup": None, "point": None, "landing": None}
            r["moments"][0]["complete"] = False
        self.assertEqual(self.check(nulls), [])

    def test_answer_before_question(self):
        problems = self.check(lambda r: r["questions"][0].update(answer_start_id="S0410"))
        self.assertIn("S0411", ids(problems))

    def test_unknown_event_id(self):
        problems = self.check(lambda r: r["moments"][0]["reactions"][1].update(event_id="E9999"))
        self.assertIn("E9999", ids(problems))

    def test_unknown_id_in_hook_and_trigger(self):
        def bad(r):
            r["moments"][0]["hook_candidates"][0]["sentence_id"] = "S8888"
            r["moments"][0]["reactions"][0]["trigger_ids"] = ["S7777"]
        self.assertTrue({"S8888", "S7777"} <= ids(self.check(bad)))

    def test_reaction_needs_sentence_or_event(self):
        problems = self.check(lambda r: r["moments"][0]["reactions"][0].update(sentence_id=None))
        self.assertTrue(problems)

    def test_empty_answers_ok(self):
        out = Pass2Output.model_validate({"ad": True})
        self.assertEqual(out.moments, [])
        self.assertEqual(validate_pass2(out, SENTENCE_IDS, EVENT_IDS), [])


class Pass3Tests(unittest.TestCase):
    def check(self, change):
        raw = copy.deepcopy(PASS3)
        change(raw)
        return validate_pass3(Pass3Output.model_validate(raw), SENTENCE_IDS, SEGMENT_IDS)

    def test_refers_to_points_forward(self):
        self.assertTrue(self.check(lambda r: r["links"][0].update(source_id="S0041", target_id="S0411")))

    def test_continues_points_back(self):
        self.assertTrue(self.check(lambda r: r["links"][2].update(source_segment="SEG11",
                                                                  target_segment="SEG02")))

    def test_unknown_segment_in_link(self):
        self.assertIn("SEG99", ids(self.check(lambda r: r["links"][2].update(target_segment="SEG99"))))

    def test_link_without_ends(self):
        self.assertTrue(self.check(lambda r: r["links"][1].update(target_id=None)))

    def test_empty_links_ok(self):
        self.assertEqual(validate_pass3(Pass3Output.model_validate({}), SENTENCE_IDS, SEGMENT_IDS), [])


if __name__ == "__main__":
    unittest.main()
