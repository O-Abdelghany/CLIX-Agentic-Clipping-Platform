"""Stage 3 architecture 2 ("direct"): chunks, the finder call, same clip format, checker + repairs,
saved files. Every model call is faked (offline)."""

import json
import unittest

from app.direct.find import find_clips, make_chunks
from app.direct.run import run_direct
from app.llm import LLMError, LLMRateLimitError
from app.schemas.builder import BuiltClip
from tests.helpers import FakeModel, FixtureCopy, make_data

# make_data: sentence n (S000n) runs from 4.5*(n-1) to 4.5*(n-1)+4 seconds.


def sid(n):
    return f"S{n:04d}"


def found(a, b, cold=None):
    return {"start_id": sid(a), "end_id": sid(b), "cold_open_id": cold and sid(cold),
            "reason": "a full story"}


def ok_check(payoff=None):
    v = {"ok": True, "reason": None}
    return {"topic_clear_early": v, "makes_sense_alone": v, "ends_on_payoff": v,
            "hook_one_reading": v, "payoff_id": payoff, "fix": None}


class ChunkTests(unittest.TestCase):
    def test_chunks_overlap_and_cover_every_sentence(self):
        data = make_data(n_sentences=100)  # about 450 s
        chunks = make_chunks(data.sentences, [], size=200, overlap=50)
        self.assertEqual([c.start for c in chunks], [0, 150, 300])
        covered = {s.sentence_id for c in chunks for s in c.sentences}
        self.assertEqual(covered, {s.sentence_id for s in data.sentences})
        shared = ({s.sentence_id for s in chunks[0].sentences}
                  & {s.sentence_id for s in chunks[1].sentences})
        self.assertTrue(shared)  # the overlap

    def test_short_episode_is_one_chunk(self):
        data = make_data(n_sentences=10)
        self.assertEqual(len(make_chunks(data.sentences, [], size=1200, overlap=180)), 1)


class FinderTests(unittest.TestCase):
    def setUp(self):
        self.data = make_data(n_sentences=60)
        self.chunks = make_chunks(self.data.sentences, [], size=1200, overlap=180)

    def test_one_call_returns_clips_in_the_same_format(self):
        fake = FakeModel({"DirectAnswer": [{"clips": [found(10, 18, cold=15), found(30, 40)]}]})
        clips, errors = find_clips(self.data.sentences, [], "fake", fake, self.chunks)
        self.assertEqual(errors, [])
        self.assertEqual(len(fake.prompts), 1)
        self.assertTrue(all(isinstance(c, BuiltClip) for c in clips))
        first = clips[0]
        self.assertEqual((first.start_id, first.end_id), (sid(10), sid(18)))
        self.assertEqual(first.cold_open.sentence_id, sid(15))
        self.assertEqual(first.source_window.scorer, "direct")
        self.assertIsNone(first.source_window.score)
        self.assertEqual(first.picked_by, "direct")
        self.assertEqual(first.model, "fake/test-model")
        self.assertEqual(first.status, "pass")

    def test_empty_list_is_allowed(self):
        clips, errors = find_clips(self.data.sentences, [], "fake",
                                   FakeModel({"DirectAnswer": [{"clips": []}]}), self.chunks)
        self.assertEqual((clips, errors), ([], []))

    def test_bad_ids_are_asked_again_then_dropped(self):
        fake = FakeModel({"DirectAnswer": [{"clips": [found(10, 18), found(20, 999)]},
                                           {"clips": [found(10, 18), found(25, 21)]}]})
        clips, errors = find_clips(self.data.sentences, [], "fake", fake, self.chunks)
        self.assertEqual(len(clips), 1)
        self.assertIn("S0999 is not one of the sentence IDs shown", fake.prompts[1][1])
        self.assertIn("comes after end", errors[0])

    def test_hard_rules_and_bad_cold_open_are_the_same_as_the_builder(self):
        fake = FakeModel({"DirectAnswer": [{"clips": [found(10, 12), found(30, 40, cold=30)]}]})
        clips, _ = find_clips(self.data.sentences, [], "fake", fake, self.chunks)
        self.assertEqual(clips[0].status, "fail")
        self.assertIn("too short", clips[0].problems[0])
        self.assertIsNone(clips[1].cold_open)
        self.assertIn("already the first sentence", clips[1].notes[0])

    def test_model_error_skips_the_chunk_and_rate_limit_stops(self):
        data = make_data(n_sentences=100)
        chunks = make_chunks(data.sentences, [], size=200, overlap=50)
        fake = FakeModel({"DirectAnswer": [LLMError("bad"), {"clips": [found(40, 50)]},
                                           LLMRateLimitError("quota")]})
        clips, errors = find_clips(data.sentences, [], "fake", fake, chunks)
        self.assertEqual(len(clips), 1)
        self.assertIn("model call failed", errors[0])
        self.assertIn("rate limit", errors[1])


class RunTests(unittest.TestCase):
    def test_checker_repairs_and_duplicates_and_files(self):
        fx = FixtureCopy()
        self.addCleanup(fx.cleanup)
        # Fixture: 6 sentences, about 50 s. Two clips found; the second is the same moment.
        finder = FakeModel({
            "DirectAnswer": [{"clips": [found(2, 6), found(1, 6)]}],
            "BoundsAnswer": [found(1, 6)],  # the repair of the first clip
        })
        bad = ok_check()
        bad["makes_sense_alone"] = {"ok": False, "reason": "starts mid-answer"}
        bad["fix"] = "start at the question S0001"
        checker = FakeModel({"CheckAnswer": [bad, ok_check(payoff="S0006"),
                                             ok_check(payoff="S0006")]})
        result = run_direct(fx.episode, finder_ask=finder, checker_ask=checker)
        self.assertEqual(result["counts"], {"accepted": 1, "duplicate": 1})
        out = fx.episode / "stage3" / "direct"
        report = json.loads((out / "checker" / "report.json").read_text("utf-8"))["clips"]
        self.assertEqual(len(report[0]["rounds"]), 2)  # found clip failed, repaired clip passed
        self.assertEqual(report[0]["rounds"][1]["clip"]["start_id"], "S0001")
        self.assertEqual(report[1]["outcome"], "duplicate")
        self.assertIn("starts mid-answer", finder.prompts[1][1])  # reasons reached the repair
        for name in ("input/chunks.json", "finder/model_calls.json", "finder/clips.json",
                     "checker/model_calls.json", "checker/report.json", "clips.json"):
            self.assertTrue((out / name).is_file(), name)
        calls = json.loads((out / "finder" / "model_calls.json").read_text("utf-8"))
        self.assertEqual([c["step"] for c in calls], ["finder", "repair"])
        final = json.loads((out / "clips.json").read_text("utf-8"))
        self.assertEqual(final["architecture"], "direct")
        self.assertEqual(final["clips"][0]["start_id"], "S0001")


if __name__ == "__main__":
    unittest.main()
