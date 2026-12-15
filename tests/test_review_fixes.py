"""Fixes from the pipeline review: each test reproduces one finding."""

import unittest

from app.llm import LLMRateLimitError
from app.schemas.stage2 import Segment, SegmentDetail, Skeleton, SkeletonSegment, MergeOutput
from app.stage2.detail import run_pass2
from app.stage2.run import run_stage2
from app.stage2.skeleton import _apply_merge
from tests.helpers import FakeModel, FixtureCopy, make_data
from tests.test_stage2_detail import by_segment, moment as p2_moment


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


if __name__ == "__main__":
    unittest.main()
