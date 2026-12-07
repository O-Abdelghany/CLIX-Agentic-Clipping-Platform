"""Fixes from the pipeline review: each test reproduces one finding."""

import unittest

from app.llm import LLMRateLimitError
from app.schemas.stage2 import Question, Segment, SegmentDetail, Skeleton, SkeletonSegment, MergeOutput
from app.stage2.detail import run_pass2
from app.stage2.run import run_stage2
from app.stage2.skeleton import _apply_merge
from app.stage3.run import revise_clips, run_stage3
from app.stage3.window import shape_window
from tests.helpers import FakeModel, FixtureCopy, make_data
from tests.test_stage2_detail import by_segment, moment as p2_moment
from tests.test_stage2_run import PASS1, pass2
from tests.test_stage3_build import scores
from tests.test_stage3_window import context, moment as w_moment


def sid(n):
    return f"S{n:04d}"


class ReviewFixTests(unittest.TestCase):
    def test_moment_only_in_context_lines_is_dropped(self):
        data = make_data(30)
        s = data.sentences
        segs = [Segment(id=f"SEG0{n}", start_id=sid(a), end_id=sid(b), start=s[a - 1].start, end=s[b - 1].end,
                        title="t", summary="s", kind="main") for n, a, b in ((1, 1, 10), (2, 11, 20), (3, 21, 30))]
        fake = FakeModel({"Pass2Output": [by_segment({"SEG02": {"ad": False, "moments": [p2_moment(8, 9)]}})] * 10})
        details, _ = run_pass2(data, Skeleton(episode_id="f", segments=segs), [], ask=fake, workers=1)
        self.assertEqual(details[1].moments, [])

    def test_question_rewind_is_capped(self):
        data = make_data(40)
        q = Question(question_id=sid(2), answer_start_id=sid(3), answer_end_id=sid(35))
        w = shape_window(w_moment(30, 33), context(data, [q]))
        self.assertEqual(w.start_id, "S0030")
        self.assertTrue(any("mid-answer" in f for f in w.flags))

    def test_moment_with_ad_at_edge_is_shrunk(self):
        data = make_data(40)
        w = shape_window(w_moment(5, 12), context(data, ad_range=(11, 13)))
        self.assertEqual((w.start_id, w.end_id), ("S0005", "S0010"))
        self.assertTrue(any("ad" in f for f in w.flags))

    def test_moment_mostly_ad_is_rejected(self):
        data = make_data(40)
        self.assertIsInstance(shape_window(w_moment(7, 12), context(data, ad_range=(8, 12))), str)

    def test_merge_never_joins_an_ad_with_content(self):
        segs = [SkeletonSegment(start_id=sid(1), end_id=sid(5), title="a", summary="", kind="main"),
                SkeletonSegment(start_id=sid(6), end_id=sid(8), title="ad", summary="", kind="ad")]
        errors = []
        joined, _ = _apply_merge(segs, [], MergeOutput(merge_with_next=[1]), errors)
        self.assertEqual(len(joined), 2)
        self.assertTrue(errors)

    def test_daily_quota_stops_stage2(self):
        fx = FixtureCopy()
        try:
            fake = FakeModel({"Pass1Output": [LLMRateLimitError("gemini: the daily free quota is used up")]})
            _, errors = run_stage2(fx.episode, ask=fake)
            self.assertEqual(len(fake.prompts), 1)  # no merge, no Pass 2, no Pass 3 calls
            self.assertEqual(errors[-1].step, "quota")
        finally:
            fx.cleanup()

    def test_daily_quota_stops_stage3_and_keeps_built_clips(self):
        fx = FixtureCopy()
        try:
            run_stage2(fx.episode, ask=FakeModel({"Pass1Output": [PASS1], "Pass2Output": [pass2] * 4,
                                                  "Pass3Output": [{"links": []}]}))
            _, clips, errors = run_stage3(fx.episode, ask=FakeModel({"ScoringOutput": [LLMRateLimitError("daily")]}))
            self.assertEqual(clips, [])
            self.assertEqual(errors[-1].step, "quota")
        finally:
            fx.cleanup()

    def test_revise_with_unknown_moment_does_not_crash(self):
        fx = FixtureCopy()
        try:
            run_stage2(fx.episode, ask=FakeModel({"Pass1Output": [PASS1], "Pass2Output": [pass2] * 4,
                                                  "Pass3Output": [{"links": []}]}))
            run_stage3(fx.episode, ask=FakeModel({"ScoringOutput": [scores()]}))
            clip_file = fx.episode / "stage3" / "clips" / "CLIP01.json"
            clip_file.write_text(clip_file.read_text(encoding="utf-8").replace("SEG02-M01", "SEG09-M09"),
                                 encoding="utf-8")
            _, clips, errors = revise_clips(fx.episode, {"CLIP01": "x"}, ask=FakeModel({}))
            self.assertEqual(len(clips), 1)
            self.assertTrue(errors)
        finally:
            fx.cleanup()

    def test_overlapping_silence_and_music_cut_once(self):
        events = [dict(event_id="E1", type="silence", start=24.0, end=27.0, speaker_id=None, confidence=None),
                  dict(event_id="E2", type="music", start=26.0, end=29.0, speaker_id=None, confidence=None)]
        w = shape_window(w_moment(5, 9), context(make_data(40, events=events)))
        self.assertEqual(len(w.edits), 1)
        self.assertEqual((w.edits[0].start, w.edits[0].end), (24.15, 28.85))


if __name__ == "__main__":
    unittest.main()
