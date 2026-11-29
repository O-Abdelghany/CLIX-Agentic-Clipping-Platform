"""Stage 3 candidates, scoring rules, cold open, revision, and the full run (fake model)."""

import json
import unittest

from app.llm import LLMError
from app.schemas.stage2 import (Energy, Hook, Parts, Segment, SegmentDetail, Span, StoredMoment,
                                StoredReaction)
from app.stage2.run import run_stage2
from app.stage3.build import build_clip, select_candidates
from app.stage3.run import load_clips, revise_clips, run_stage3
from app.stage3.window import Stage3Context
from tests.helpers import FakeModel, FixtureCopy, make_data
from tests.test_stage2_run import PASS1, pass2


def sid(n):
    return f"S{n:04d}"


def stored(mid, a, b, seg="SEG01", **extra):
    base = dict(id=mid, segment_id=seg, start=4.5 * (a - 1), end=4.5 * (b - 1) + 4, type="story",
                start_id=sid(a), end_id=sid(b), complete=True)
    base.update(extra)
    return StoredMoment(**base)


def scores(hook=4, sc=4, value=4, complete=4, energy=3, reactions=2, **extra):
    def s(n):
        return {"score": n, "evidence": "S0005"}
    out = {"hook": s(hook), "self_contained": s(sc), "value": s(value), "complete": s(complete),
           "energy": s(energy), "reactions": s(reactions), "title": "عنوان"}
    out.update(extra)
    return out


class CandidateTests(unittest.TestCase):
    def test_ranking_skips_ads_and_limits(self):
        strong = stored("SEG01-M01", 1, 3, parts=Parts(setup=Span(start_id=sid(1), end_id=sid(1)),
                                                        landing=Span(start_id=sid(3), end_id=sid(3))),
                        value="v", reactions=[StoredReaction(type="laughter")] * 2)
        weak = stored("SEG01-M02", 5, 6, complete=False)
        ad = stored("SEG02-M01", 8, 9, seg="SEG02", value="v")
        details = [SegmentDetail(segment_id="SEG01", ad=False, moments=[weak, strong]),
                   SegmentDetail(segment_id="SEG02", ad=True, moments=[ad])]
        self.assertEqual([m.id for m in select_candidates(details, 5)], ["SEG01-M01", "SEG01-M02"])
        self.assertEqual(len(select_candidates(details, 1)), 1)


class BuildClipTests(unittest.TestCase):
    def setUp(self):
        self.data = make_data(20)
        s = self.data.sentences
        self.segment = Segment(id="SEG01", start_id=sid(1), end_id=sid(20), start=s[0].start,
                               end=s[19].end, title="t", summary="s", kind="main")
        self.ctx = Stage3Context(self.data, [self.segment], [SegmentDetail(segment_id="SEG01", ad=False)])
        hooks = [Hook(sentence_id=sid(7), why="punchy", makes_sense_alone=True, gives_away_answer=False),
                 Hook(sentence_id=sid(8), why="answer", makes_sense_alone=True, gives_away_answer=True)]
        self.moment = stored("SEG01-M01", 5, 8, hook_candidates=hooks, energy=Energy(speaker_id="SPK1"))

    def build(self, reply, **kw):
        fake = FakeModel({"ScoringOutput": reply if isinstance(reply, list) else [reply]})
        clip, reason = build_clip(self.moment, self.ctx, self.segment, "fake", fake, **kw)
        return clip, reason, fake

    def test_passing_clip(self):
        clip, reason, fake = self.build(scores())
        self.assertIsNone(reason)
        self.assertEqual(clip.status, "pass")
        self.assertEqual(clip.total, 4 * 4 + 3 + 2 * 2)
        self.assertEqual([p.role for p in clip.pieces], ["main"])
        self.assertEqual(clip.title, "عنوان")
        self.assertIn("S0007 (punchy", fake.prompts[0][1])
        self.assertIn("pick ONE of these\nsentences to play first: S0007.", fake.prompts[0][1])

    def test_core_below_pass_mark_fails(self):
        clip, _, _ = self.build(scores(value=2))
        self.assertEqual(clip.status, "fail")

    def test_cold_open_for_weak_opening(self):
        clip, _, _ = self.build(scores(hook=2, cold_open_id=sid(7),
                                       cold_open_hook={"score": 4, "evidence": "S0007"}))
        self.assertEqual([(p.role, p.start_id) for p in clip.pieces], [("cold_open", "S0007"), ("main", "S0005")])
        self.assertEqual(clip.scores["hook"].score, 4)
        self.assertEqual(clip.status, "pass")
        self.assertAlmostEqual(clip.duration, (4.5 * 7 + 4 - 18.0) + 4.0)

    def test_cold_open_ignored_when_opening_is_fine(self):
        clip, _, _ = self.build(scores(hook=4, cold_open_id=sid(7)))
        self.assertEqual([p.role for p in clip.pieces], ["main"])
        self.assertTrue(clip.flags)

    def test_cold_open_that_gives_away_answer_is_ignored(self):
        clip, _, _ = self.build(scores(hook=2, cold_open_id=sid(8)))
        self.assertEqual([p.role for p in clip.pieces], ["main"])
        self.assertEqual(clip.status, "fail")  # hook stays 2

    def test_model_error_is_a_reason_not_a_crash(self):
        clip, reason, _ = self.build(LLMError("quota"))
        self.assertIsNone(clip)
        self.assertIn("quota", reason)

    def test_feedback_can_move_cut_points(self):
        clip, _, fake = self.build([scores(new_end_id=sid(10)), scores(title="new")],
                                   feedback="ends mid-thought, extend", round_no=2)
        self.assertEqual(clip.pieces[-1].end_id, "S0010")
        self.assertEqual((clip.round, clip.title), (2, "new"))
        self.assertIn("FEEDBACK FROM THE CLIP REVIEWER", fake.prompts[0][1])
        self.assertIn("(context) S0004|", fake.prompts[0][1])


class RunStage3Tests(unittest.TestCase):
    def setUp(self):
        self.fx = FixtureCopy()
        run_stage2(self.fx.episode, ask=FakeModel({"Pass1Output": [PASS1], "Pass2Output": [pass2] * 4,
                                                   "Pass3Output": [{"links": []}]}))

    def tearDown(self):
        self.fx.cleanup()

    def test_full_run_and_revision(self):
        folder, clips, errors = run_stage3(self.fx.episode, ask=FakeModel({"ScoringOutput": [scores()]}))
        self.assertEqual(errors, [])
        index = json.loads((folder / "index.json").read_text(encoding="utf-8"))
        self.assertEqual([c["clip_id"] for c in index], ["CLIP01"])
        clip = load_clips(self.fx.episode)[0]
        self.assertEqual(clip.moment_id, "SEG02-M01")
        self.assertTrue(any("الفلوس" in f for f in clip.flags))  # context Stage 2 could not resolve

        _, clips, _ = revise_clips(self.fx.episode, {"CLIP01": "title does not match"},
                                   ask=FakeModel({"ScoringOutput": [scores(title="أوضح")]}))
        self.assertEqual((clips[0].round, clips[0].title), (2, "أوضح"))

    def test_revision_stops_after_max_rounds(self):
        run_stage3(self.fx.episode, ask=FakeModel({"ScoringOutput": [scores()]}))
        for _ in range(2):
            revise_clips(self.fx.episode, {"CLIP01": "x"}, ask=FakeModel({"ScoringOutput": [scores()]}))
        _, clips, _ = revise_clips(self.fx.episode, {"CLIP01": "x"}, ask=FakeModel({}))
        self.assertEqual(clips[0].status, "fail")
        self.assertTrue(any("dropped" in f for f in clips[0].flags))


if __name__ == "__main__":
    unittest.main()


class SingleSentenceTests(unittest.TestCase):
    """Real run: Pass 2 tagged "It's very inspiring الحقيقة." (1.7 s) as an opinion moment and
    it passed. One sentence cannot have both a setup and a landing (rubric B4)."""

    def test_single_sentence_clip_cannot_pass_complete(self):
        data = make_data(20)
        s = data.sentences
        segment = Segment(id="SEG01", start_id=sid(1), end_id=sid(20), start=s[0].start, end=s[19].end,
                          title="t", summary="s", kind="main")
        ctx = Stage3Context(data, [segment], [SegmentDetail(segment_id="SEG01", ad=False)])
        fake = FakeModel({"ScoringOutput": [scores(complete=4)]})
        clip, _ = build_clip(stored("SEG01-M01", 5, 5), ctx, segment, "fake", fake)
        self.assertEqual(clip.scores["complete"].score, 2)
        self.assertEqual(clip.status, "fail")
