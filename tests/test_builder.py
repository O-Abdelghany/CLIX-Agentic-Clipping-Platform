"""Stage 3 builder: window choice, prompt lines, model answers, trims, hard rules, cold open,
the swappable picker, and a full run. Every model call is faked (offline)."""

import csv
import json
import unittest

from app.builder.build import (Bounds, Candidate, LLMBoundsPicker, LLMColdOpenPicker, build_clip,
                               format_lines, is_filler, make_request, top_windows, trim_edges)
from app.builder.run import build_episode, run_builder
from app.llm import LLMError, LLMRateLimitError
from app.schemas.stage1 import Sentence, Word
from tests.helpers import FakeModel, FixtureCopy, make_data

# make_data: sentence n (S000n) runs from 4.5*(n-1) to 4.5*(n-1)+4 seconds.


def sid(n):
    return f"S{n:04d}"


def bounds(a, b, reason="good story"):
    return {"start_id": sid(a), "end_id": sid(b), "reason": reason}


def request_for(data, start=40.0, end=100.0, score=0.9):
    return make_request(data.sentences, data.events, Candidate("fake", start, end, score, "trained"))


def with_text(data, n, text):
    s = data.sentences[n - 1]
    data.sentences[n - 1] = s.model_copy(update={"text": text})


class WindowChoiceTests(unittest.TestCase):
    def test_keeps_best_non_overlapping_windows(self):
        cands = [Candidate("e", t, t + 60, sc) for t, sc in
                 [(0, 0.2), (15, 0.9), (30, 0.8), (90, 0.7), (105, 0.95), (300, 0.1)]]
        picked = top_windows(cands, 3)
        self.assertEqual([(c.start, c.score) for c in picked], [(105, 0.95), (15, 0.9), (300, 0.1)])

    def test_request_takes_sentences_around_the_window(self):
        data = make_data(n_sentences=200)
        req = make_request(data.sentences, data.events, Candidate("e", 400, 460, 0.5),
                           context_seconds=150)
        self.assertTrue(all(s.end > 250 and s.start < 610 for s in req.sentences))
        self.assertEqual(len(req.sentences), len([s for s in data.sentences
                                                  if s.end > 250 and s.start < 610]))


class LinesTests(unittest.TestCase):
    def test_lines_have_id_speaker_time_and_window_marks(self):
        data = make_data(n_sentences=5)
        text = format_lines(data.sentences, [], window=(9.0, 14.0))
        lines = text.splitlines()
        self.assertTrue(lines[0].startswith("   S0001|SPK1|00:00|"))
        self.assertTrue(lines[2].startswith(">> S0003|SPK1|00:09|"))
        self.assertTrue(lines[3].startswith("   S0004"))

    def test_short_pauses_are_hidden_laughs_are_shown(self):
        data = make_data(n_sentences=3, events=[
            dict(event_id="E1", type="silence", start=4.1, end=4.5, speaker_id=None, confidence=None),
            dict(event_id="E2", type="silence", start=8.6, end=10.6, speaker_id=None, confidence=None),
            dict(event_id="E3", type="laughter", start=9.5, end=10.0, speaker_id="SPK2", confidence=0.7)])
        text = format_lines(data.sentences, data.events)
        self.assertNotIn("E1", text)
        self.assertIn("[E2 silence 2.0s]", text)
        self.assertIn("[E3 laughter: SPK2]", text)

    def test_arabic_text_is_kept_as_is(self):
        data = make_data(n_sentences=2)
        with_text(data, 1, "أنا كنت شغال في البنك، you know?")
        self.assertIn("أنا كنت شغال في البنك، you know?", format_lines(data.sentences))


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.data = make_data(n_sentences=60)

    def test_one_call_gives_start_and_end(self):
        fake = FakeModel({"BoundsAnswer": [bounds(10, 18)]})
        clip, why = build_clip(request_for(self.data), LLMBoundsPicker(fake))
        self.assertIsNone(why)
        self.assertEqual((clip.start_id, clip.end_id), (sid(10), sid(18)))
        self.assertEqual((clip.start, clip.end), (40.5, 4.5 * 17 + 4))
        self.assertEqual(clip.status, "pass")
        self.assertEqual(clip.source_window.score, 0.9)
        self.assertEqual(clip.source_window.scorer, "trained")
        self.assertEqual(clip.picked_by, "llm")
        self.assertEqual(clip.model, "fake/test-model")
        self.assertEqual(len(fake.prompts), 1)
        self.assertIn(">> S0010", fake.prompts[0][1])

    def test_bad_id_is_asked_again_once(self):
        fake = FakeModel({"BoundsAnswer": [bounds(10, 999), bounds(10, 18)]})
        clip, _ = build_clip(request_for(self.data), LLMBoundsPicker(fake))
        self.assertEqual(clip.end_id, sid(18))
        self.assertIn("S0999 is not one of the sentence IDs shown", fake.prompts[1][1])

    def test_bad_ids_twice_give_no_clip(self):
        fake = FakeModel({"BoundsAnswer": [bounds(18, 10), bounds(18, 10)]})
        clip, why = build_clip(request_for(self.data), LLMBoundsPicker(fake))
        self.assertIsNone(clip)
        self.assertIn("comes after end", why)

    def test_id_outside_the_range_shown_is_refused(self):
        far = len(self.data.sentences)  # exists in the episode, but far from this window
        fake = FakeModel({"BoundsAnswer": [bounds(10, far), bounds(10, far)]})
        clip, why = build_clip(request_for(self.data), LLMBoundsPicker(fake))
        self.assertIsNone(clip)
        self.assertIn("not one of the sentence IDs shown", why)

    def test_model_may_say_no_clip(self):
        fake = FakeModel({"BoundsAnswer": [{"start_id": None, "end_id": None, "reason": "ads"}]})
        clip, why = build_clip(request_for(self.data), LLMBoundsPicker(fake))
        self.assertIsNone(clip)
        self.assertIn("no good clip", why)

    def test_model_error_is_recorded_not_raised(self):
        fake = FakeModel({"BoundsAnswer": [LLMError("bad JSON twice")]})
        clip, why = build_clip(request_for(self.data), LLMBoundsPicker(fake))
        self.assertIsNone(clip)
        self.assertIn("model call failed", why)

    def test_too_short_and_too_long_fail(self):
        short, _ = build_clip(request_for(self.data),
                              LLMBoundsPicker(FakeModel({"BoundsAnswer": [bounds(10, 12)]})))
        self.assertEqual(short.status, "fail")
        self.assertIn("too short", short.problems[0])
        long, _ = build_clip(request_for(self.data, 100, 160),
                             LLMBoundsPicker(FakeModel({"BoundsAnswer": [bounds(1, 60)]})))
        self.assertEqual(long.status, "fail")
        self.assertIn("too long", long.problems[0])

    def test_ending_on_a_question_fails(self):
        with_text(self.data, 18, "طب وانت عملت ايه بعد كده؟")
        clip, _ = build_clip(request_for(self.data),
                             LLMBoundsPicker(FakeModel({"BoundsAnswer": [bounds(10, 18)]})))
        self.assertEqual(clip.status, "fail")
        self.assertIn("ends on a question (S0018)", clip.problems[0])


class TrimTests(unittest.TestCase):
    def test_filler_sentences_at_the_edges_are_dropped(self):
        data = make_data(n_sentences=60)
        with_text(data, 10, "يعني...")
        with_text(data, 20, "Um, okay.")
        clip, _ = build_clip(request_for(data),
                             LLMBoundsPicker(FakeModel({"BoundsAnswer": [bounds(10, 20)]})))
        self.assertEqual((clip.start_id, clip.end_id), (sid(11), sid(19)))
        self.assertEqual(len(clip.trims), 2)

    def test_filler_detection(self):
        def s(text):
            return Sentence(sentence_id="S1", speaker_id="A", start=0, end=1, text=text,
                            language="mixed", confidence=None, words=[])
        self.assertTrue(is_filler(s("اه يعني")))
        self.assertTrue(is_filler(s("")))
        self.assertFalse(is_filler(s("يعني الفكرة إن الفلوس مش كل حاجة")))

    def test_silence_before_first_word_and_after_last_word_is_cut(self):
        words = [Word(text="hello", start=2.0, end=2.4, confidence=None),
                 Word(text="there", start=2.5, end=3.0, confidence=None),
                 Word(text="x", start=None, end=None, confidence=None)]
        s = Sentence(sentence_id="S1", speaker_id="A", start=0.0, end=6.0, text="hello there x",
                     language="en", confidence=None, words=words)
        kept, start, end, notes = trim_edges([s], pad=0.15)
        self.assertEqual((start, end), (1.85, 3.15))
        self.assertEqual(len(notes), 2)


class ColdOpenTests(unittest.TestCase):
    def setUp(self):
        self.data = make_data(n_sentences=60)

    def run_with(self, cold_reply):
        fake = FakeModel({"BoundsAnswer": [bounds(10, 18)], "ColdOpenAnswer": [cold_reply]})
        return build_clip(request_for(self.data), LLMBoundsPicker(fake), LLMColdOpenPicker(fake))[0]

    def test_good_cold_open_is_added(self):
        clip = self.run_with({"sentence_id": sid(15), "reason": "strong line"})
        self.assertEqual(clip.cold_open.sentence_id, sid(15))
        self.assertAlmostEqual(clip.duration, (clip.end - clip.start) + 4.0)

    def test_none_is_allowed(self):
        clip = self.run_with({"sentence_id": None, "reason": "opening is strong"})
        self.assertIsNone(clip.cold_open)
        self.assertEqual(clip.notes, [])

    def test_first_sentence_or_outside_clip_is_ignored(self):
        for bad, text in ((sid(10), "already the first"), (sid(30), "not a sentence of the clip")):
            clip = self.run_with({"sentence_id": bad, "reason": "x"})
            self.assertIsNone(clip.cold_open)
            self.assertIn(text, clip.notes[0])
            self.assertEqual(clip.status, "pass")  # a bad cold open is dropped, not a failure


class SwapTests(unittest.TestCase):
    def test_a_trained_picker_can_replace_the_llm(self):
        class TrainedPicker:  # what a start/end model would look like
            name = "trained"

            def pick(self, request):
                return Bounds(start_id=request.sentences[2].sentence_id,
                              end_id=request.sentences[12].sentence_id)

        clip, _ = build_clip(request_for(make_data(n_sentences=60)), TrainedPicker())
        self.assertEqual(clip.picked_by, "trained")
        self.assertIsNone(clip.model)
        self.assertEqual(clip.status, "pass")


class RunTests(unittest.TestCase):
    def test_rate_limit_stops_and_keeps_finished_clips(self):
        data = make_data(n_sentences=200)
        fake = FakeModel({"BoundsAnswer": [bounds(10, 18), LLMRateLimitError("quota")]})
        cands = [Candidate("fake", 40, 100, 0.9), Candidate("fake", 500, 560, 0.8),
                 Candidate("fake", 700, 760, 0.7)]
        out = build_episode(data, cands, LLMBoundsPicker(fake), None)
        self.assertEqual(len(out["clips"]), 1)
        self.assertEqual(len(out["errors"]), 1)
        self.assertIn("rate limit", out["errors"][0]["error"])

    def test_untimed_sentences_are_skipped_not_fatal(self):
        from app.builder.run import load_episode
        fx = FixtureCopy()
        self.addCleanup(fx.cleanup)
        rows = fx.read("transcript.json")
        rows[2]["start"] = rows[2]["end"] = None
        rows[3]["language"] = None
        fx.write("transcript.json", rows)
        data = load_episode(fx.episode)
        self.assertEqual(len(data.sentences), len(rows) - 1)
        self.assertEqual(len(data.skipped), 1)
        self.assertIn("no start/end time", data.skipped[0])

    def test_full_run_writes_clips_json(self):
        fx = FixtureCopy()
        self.addCleanup(fx.cleanup)
        ep = fx.read("episode.json")["episode_id"]
        scores = fx.episode / "trained_scores.csv"
        with open(scores, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["ep", "start", "end", "score"])
            w.writerow([ep, 0, 60, 0.8])
            w.writerow(["other_episode", 0, 60, 0.99])
        fake = FakeModel({"BoundsAnswer": [{"start_id": "S0001", "end_id": "S0006",
                                            "reason": "قصة كاملة"}]})
        result = run_builder(fx.episode, scores, top=5, cold_open=False,
                             picker=LLMBoundsPicker(fake))
        saved = json.loads((fx.episode / "stage3" / "builder" / "clips.json").read_text("utf-8"))
        self.assertEqual(len(saved["clips"]), 1)
        clip = saved["clips"][0]
        self.assertEqual((clip["start_id"], clip["end_id"]), ("S0001", "S0006"))
        self.assertEqual(clip["source_window"]["scorer"], "trained")
        self.assertIn("قصة كاملة", (fx.episode / "stage3" / "builder" / "clips.json")
                      .read_text("utf-8"))  # Arabic saved as text, not \u escapes
        self.assertEqual(result["episode_id"], ep)


if __name__ == "__main__":
    unittest.main()
