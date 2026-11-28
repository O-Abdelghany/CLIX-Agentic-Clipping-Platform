"""Stage 3 window rules (plain code): Q&A, context extension, ads, silence trims."""

import unittest

from app.schemas.stage2 import NeedsContext, Question, Segment, SegmentDetail, StoredMoment
from app.stage3.window import Stage3Context, shape_window
from tests.helpers import make_data

# make_data: sentence i (1-based) runs from 4.5*(i-1) to 4.5*(i-1)+4.0


def sid(n):
    return f"S{n:04d}"


def moment(a, b, **extra):
    return StoredMoment(id="SEG01-M01", segment_id="SEG01", start=4.5 * (a - 1), end=4.5 * (b - 1) + 4,
                        type="story", start_id=sid(a), end_id=sid(b), complete=True, **extra)


def context(data, questions=(), ad_range=None):
    s = data.sentences
    segs = [Segment(id="SEG01", start_id=sid(1), end_id=sid(40), start=s[0].start, end=s[39].end,
                    title="t", summary="s", kind="main")]
    details = [SegmentDetail(segment_id="SEG01", ad=False, questions=list(questions))]
    if ad_range:
        a, b = ad_range
        segs = [Segment(id="SEG01", start_id=sid(1), end_id=sid(a - 1), start=0, end=1, title="t",
                        summary="s", kind="main"),
                Segment(id="SEG02", start_id=sid(a), end_id=sid(b), start=0, end=1, title="ad",
                        summary="s", kind="ad"),
                Segment(id="SEG03", start_id=sid(b + 1), end_id=sid(40), start=0, end=1, title="t",
                        summary="s", kind="main")]
        details = [SegmentDetail(segment_id="SEG01", ad=False, questions=list(questions)),
                   SegmentDetail(segment_id="SEG02", ad=True), SegmentDetail(segment_id="SEG03", ad=False)]
    return Stage3Context(data, segs, details)


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.data = make_data(40)

    def test_plain_moment(self):
        w = shape_window(moment(5, 8), context(self.data))
        self.assertEqual((w.start_id, w.end_id), ("S0005", "S0008"))
        self.assertEqual(w.edits, [])

    def test_starts_mid_answer_extends_to_question(self):
        q = Question(question_id=sid(3), answer_start_id=sid(4), answer_end_id=sid(8))
        w = shape_window(moment(5, 8), context(self.data, [q]))
        self.assertEqual(w.start_id, "S0003")

    def test_question_inside_extends_to_answer_end(self):
        q = Question(question_id=sid(7), answer_start_id=sid(8), answer_end_id=sid(10))
        w = shape_window(moment(5, 8), context(self.data, [q]))
        self.assertEqual(w.end_id, "S0010")

    def test_answer_too_far_rejects(self):
        q = Question(question_id=sid(7), answer_start_id=sid(8), answer_end_id=sid(30))
        result = shape_window(moment(5, 8), context(self.data, [q]))
        self.assertIsInstance(result, str)
        self.assertIn("answer", result)

    def test_context_close_extends_far_flags(self):
        near = moment(10, 12, needs_context=[NeedsContext(phrase="it", sentence_id=sid(10), points_to=sid(7))])
        w = shape_window(near, context(self.data))
        self.assertEqual(w.start_id, "S0007")
        far = moment(20, 22, needs_context=[NeedsContext(phrase="that app", sentence_id=sid(20),
                                                           points_to=sid(2))])
        w = shape_window(far, context(self.data))
        self.assertEqual(w.start_id, "S0020")
        self.assertTrue(any("that app" in f for f in w.flags))

    def test_unresolved_context_is_flagged(self):
        m = moment(10, 12, needs_context=[NeedsContext(phrase="he", sentence_id=sid(11))])
        self.assertTrue(shape_window(m, context(self.data)).flags)

    def test_extension_into_ad_is_undone(self):
        m = moment(10, 12, needs_context=[NeedsContext(phrase="it", sentence_id=sid(10), points_to=sid(7))])
        w = shape_window(m, context(self.data, ad_range=(8, 9)))
        self.assertEqual(w.start_id, "S0010")
        self.assertTrue(any("ad" in f for f in w.flags))

    def test_moment_with_ad_inside_keeps_longest_side(self):
        w = shape_window(moment(7, 12), context(self.data, ad_range=(8, 9)))
        self.assertEqual((w.start_id, w.end_id), ("S0010", "S0012"))  # decision 19

    def test_long_silence_and_music_trimmed(self):
        events = [dict(event_id="E0001", type="silence", start=24.0, end=27.0, speaker_id=None, confidence=None),
                  dict(event_id="E0002", type="silence", start=28.0, end=28.5, speaker_id=None, confidence=None),
                  dict(event_id="E0003", type="music", start=30.0, end=32.0, speaker_id=None, confidence=None)]
        data = make_data(40, events=events)
        w = shape_window(moment(5, 9), context(data))
        self.assertEqual([(e.type, e.start, e.end) for e in w.edits],
                         [("trim_silence", 24.15, 26.85), ("trim_music", 30.15, 31.85)])
        self.assertAlmostEqual(w.duration, (4.5 * 8 + 4 - 18.0) - 2.7 - 1.7)


if __name__ == "__main__":
    unittest.main()
