"""Pass 2 (detail per segment) and edge repair, with a fake model."""

import unittest

from app.llm import LLMError
from app.schemas.stage2 import Segment, Skeleton
from app.stage2.detail import run_pass2
from tests.helpers import FakeModel, make_data


def sid(n):
    return f"S{n:04d}"


def moment(a, b, **extra):
    m = {"type": "story", "start_id": sid(a), "end_id": sid(b), "confidence": 0.8,
         "parts": {"setup": {"start_id": sid(a), "end_id": sid(a)}, "point": None,
                   "landing": {"start_id": sid(b), "end_id": sid(b)}},
         "complete": True, "hook_candidates": [{"sentence_id": sid(a), "why": "x",
                                                "makes_sense_alone": True, "gives_away_answer": False}],
         "value": "v"}
    m.update(extra)
    return m


def by_segment(answers):
    """Fake reply chosen by the segment label in the prompt."""
    def reply(prompt):
        for label, answer in answers.items():
            if f"THIS SEGMENT: {label} " in prompt:
                result = answer.pop(0) if isinstance(answer, list) else answer
                return result
        return {"ad": False}
    return reply


class Pass2Tests(unittest.TestCase):
    def setUp(self):
        laugh = dict(event_id="E0001", type="laughter", start=10.0, end=11.0, speaker_id="SPK2",
                     confidence=0.9)
        self.data = make_data(30, events=[laugh])
        s = self.data.sentences

        def seg(n, a, b, kind="main"):
            return Segment(id=f"SEG{n:02d}", start_id=sid(a), end_id=sid(b), start=s[a - 1].start,
                           end=s[b - 1].end, title=f"title {n}", summary="sum", thread="t", kind=kind)
        self.skeleton = Skeleton(episode_id="fake", segments=[seg(1, 1, 10), seg(2, 11, 20, "ad"),
                                                              seg(3, 21, 30)])

    def run2(self, answers, n_calls=10):
        fake = FakeModel({"Pass2Output": [by_segment(answers)] * n_calls})
        details, errors = run_pass2(self.data, self.skeleton, [], ask=fake, workers=2)
        return details, errors, fake

    def test_valid_moment_enriched(self):
        reaction = {"type": "laughter", "who": "SPK2", "event_id": "E0001", "trigger_ids": [sid(3)]}
        details, errors, _ = self.run2({"SEG01": {"ad": False, "moments": [moment(2, 5, reactions=[reaction])],
                                                  "questions": [{"question_id": sid(2),
                                                                 "answer_start_id": sid(3),
                                                                 "answer_end_id": sid(5)}]}})
        self.assertEqual(errors, [])
        self.assertEqual([d.segment_id for d in details], ["SEG01", "SEG02", "SEG03"])
        m = details[0].moments[0]
        self.assertEqual(m.id, "SEG01-M01")
        self.assertEqual((m.start, m.end), (self.data.sentences[1].start, self.data.sentences[4].end))
        self.assertIsNotNone(m.energy.average_percentile)
        self.assertEqual((m.reactions[0].start, m.reactions[0].end), (10.0, 11.0))
        self.assertIsNone(m.reactions[0].strength)  # only one laughter event: too little data

    def test_ad_from_skeleton_kind(self):
        details, _, _ = self.run2({})
        self.assertTrue(details[1].ad)
        self.assertFalse(details[0].ad)

    def test_context_lines_are_visible_but_marked(self):
        _, _, fake = self.run2({})
        prompt = [p for _, p in fake.prompts if "THIS SEGMENT: SEG03 " in p][0]
        self.assertIn("(context) S0018|", prompt)
        self.assertNotIn("S0017|", prompt)  # only 3 context sentences

    def test_out_of_range_retried_then_dropped(self):
        bad = {"ad": False, "moments": [moment(2, 5), moment(3, 25)],
               "questions": [{"question_id": sid(2), "answer_start_id": sid(26), "answer_end_id": sid(27)}]}
        details, errors, fake = self.run2({"SEG01": [bad, bad]})
        seg01_calls = [p for _, p in fake.prompts if "THIS SEGMENT: SEG01 " in p]
        self.assertEqual(len(seg01_calls), 2)
        self.assertIn("S0025", seg01_calls[1])
        self.assertEqual([m.start_id for m in details[0].moments], ["S0002"])  # broken moment dropped
        self.assertIsNone(details[0].questions[0].answer_start_id)  # bad answer removed, question kept
        self.assertTrue(any(e.step == "pass2 SEG01" for e in errors))

    def test_bad_hook_removed_moment_kept(self):
        m = moment(2, 5)
        m["hook_candidates"].append({"sentence_id": "S9999", "why": "x", "makes_sense_alone": True,
                                     "gives_away_answer": False})
        details, _, _ = self.run2({"SEG01": [{"ad": False, "moments": [m]}] * 2})
        self.assertEqual([h.sentence_id for h in details[0].moments[0].hook_candidates], ["S0002"])

    def test_points_to_may_point_outside_segment(self):
        m = moment(22, 25, needs_context=[{"phrase": "that", "sentence_id": sid(23), "points_to": sid(2)}])
        details, errors, _ = self.run2({"SEG03": {"ad": False, "moments": [m]}})
        self.assertEqual(errors, [])
        self.assertEqual(details[2].moments[0].needs_context[0].points_to, "S0002")

    def test_model_error_recorded(self):
        fake = FakeModel({"Pass2Output": [LLMError("busy")] * 3})
        details, errors = run_pass2(self.data, self.skeleton, [], ask=fake, workers=1)
        self.assertEqual(len(details), 3)
        self.assertEqual(len(errors), 3)
        self.assertEqual(details[0].moments, [])


class EdgeRepairTests(unittest.TestCase):
    def setUp(self):
        self.data = make_data(30)
        s = self.data.sentences

        def seg(n, a, b):
            return Segment(id=f"SEG{n:02d}", start_id=sid(a), end_id=sid(b), start=s[a - 1].start,
                           end=s[b - 1].end, title=f"title {n}", summary="sum", thread="t", kind="main")
        self.skeleton = Skeleton(episode_id="fake", segments=[seg(1, 1, 10), seg(2, 11, 20), seg(3, 21, 30)])

    def test_two_halves_joined(self):
        answers = {
            "SEG01": {"ad": False, "moments": [moment(2, 4), moment(8, 10, cut_at_end=True, complete=False)]},
            "SEG02": {"ad": False, "moments": [moment(11, 13, cut_at_start=True), moment(16, 18)]},
            "SEG01+SEG02": {"ad": False, "moments": [moment(8, 13)]},
        }
        fake = FakeModel({"Pass2Output": [by_segment(answers)] * 10})
        details, errors = run_pass2(self.data, self.skeleton, [], ask=fake, workers=1)
        self.assertEqual(errors, [])
        seg1 = [(m.id, m.start_id, m.end_id, m.repaired) for m in details[0].moments]
        self.assertEqual(seg1, [("SEG01-M01", "S0002", "S0004", False), ("SEG01-M02", "S0008", "S0013", True)])
        self.assertEqual([m.start_id for m in details[1].moments], ["S0016"])

    def test_one_side_flagged(self):
        answers = {
            "SEG02": {"ad": False, "moments": [moment(18, 20, cut_at_end=True)]},
            "SEG02+SEG03": {"ad": False, "moments": [moment(18, 23)]},
        }
        fake = FakeModel({"Pass2Output": [by_segment(answers)] * 10})
        details, _ = run_pass2(self.data, self.skeleton, [], ask=fake, workers=1)
        self.assertEqual([(m.start_id, m.end_id, m.repaired) for m in details[1].moments],
                         [("S0018", "S0023", True)])

    def test_repair_without_joined_moment_keeps_halves(self):
        answers = {
            "SEG01": {"ad": False, "moments": [moment(8, 10, cut_at_end=True)]},
            "SEG02": {"ad": False, "moments": [moment(11, 13, cut_at_start=True)]},
            "SEG01+SEG02": {"ad": False, "moments": [moment(8, 9)]},
        }
        fake = FakeModel({"Pass2Output": [by_segment(answers)] * 10})
        details, errors = run_pass2(self.data, self.skeleton, [], ask=fake, workers=1)
        self.assertEqual(len(details[0].moments) + len(details[1].moments), 2)
        self.assertTrue(any("repair" in e.step for e in errors))


if __name__ == "__main__":
    unittest.main()
