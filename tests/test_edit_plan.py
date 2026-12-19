"""Stage 5 edit plan: play order, video offset, word times, captions, title, and a full run.
Every model call is faked (offline)."""

import json
import tempfile
import unittest
from pathlib import Path

from app.edit.plan import (LLMTitler, caption_cues, make_pieces, plan_clip, text_direction,
                           word_times)
from app.edit.run import run_edit_plan
from app.llm import LLMError, LLMRateLimitError
from app.schemas.builder import BuiltClip, ColdOpen, SourceWindow
from app.schemas.stage1 import Sentence, Word
from tests.helpers import FakeModel


def word(text, start, end):
    return Word(text=text, start=start, end=end, confidence=None)


def sentence(n, start, end, words, speaker="SPK1", text=None):
    return Sentence(sentence_id=f"S{n:04d}", speaker_id=speaker, start=start, end=end,
                    text=text or " ".join(w.text for w in words), language="mixed",
                    confidence=None, words=words)


def timed_sentence(n, start, texts, step=0.5):
    """Words of `step` seconds each, back to back, from `start`."""
    words = [word(t, start + k * step, start + (k + 1) * step) for k, t in enumerate(texts)]
    return sentence(n, start, start + len(texts) * step, words)


def clip(start_id, end_id, start, end, cold=None, clip_id="CLIP01"):
    duration = end - start + ((cold.end - cold.start) if cold else 0)
    return BuiltClip(clip_id=clip_id, episode_id="ep", start_id=start_id, end_id=end_id,
                     start=start, end=end, duration=duration, cold_open=cold,
                     source_window=SourceWindow(start=0, end=60, score=0.9, scorer="trained"),
                     picked_by="llm", status="pass")


# Ten sentences, 4 words each, 0.5 s per word: sentence n runs 10*(n-1) .. 10*(n-1)+2.
EPISODE = [timed_sentence(n, 10.0 * (n - 1), [f"w{n}a", f"w{n}b", f"w{n}c", f"w{n}d"])
           for n in range(1, 11)]


class PiecesTests(unittest.TestCase):
    def test_main_part_only(self):
        pieces = make_pieces(clip("S0002", "S0005", 10.0, 42.0), EPISODE, video_offset=0.0)
        self.assertEqual(len(pieces), 1)
        p = pieces[0]
        self.assertEqual((p.kind, p.episode_start, p.episode_end), ("main", 10.0, 42.0))
        self.assertEqual((p.out_start, p.out_end), (0.0, 32.0))

    def test_cold_open_plays_first_then_main(self):
        cold = ColdOpen(sentence_id="S0004", start=30.0, end=32.0)
        pieces = make_pieces(clip("S0002", "S0005", 10.0, 42.0, cold), EPISODE, video_offset=0.0)
        self.assertEqual([p.kind for p in pieces], ["cold_open", "main"])
        self.assertEqual((pieces[0].out_start, pieces[0].out_end), (0.0, 2.0))
        self.assertEqual((pieces[1].out_start, pieces[1].out_end), (2.0, 34.0))

    def test_video_offset_shifts_only_video_times(self):
        # Stage 0 kept a test window that starts 60 s into the video: episode 0 s = video 60 s.
        p = make_pieces(clip("S0002", "S0005", 10.0, 42.0), EPISODE, video_offset=60.0)[0]
        self.assertEqual((p.episode_start, p.video_start, p.video_end), (10.0, 70.0, 102.0))


class WordTimesTests(unittest.TestCase):
    def test_timed_words_are_kept(self):
        times = word_times(EPISODE[0])
        self.assertEqual(times[1], ("w1b", 0.5, 1.0))

    def test_untimed_words_share_the_gap_by_length(self):
        s = sentence(1, 0.0, 4.0, [word("aa", 0.0, 1.0), word("b", None, None),
                                   word("ccc", None, None), word("d", 3.0, 4.0)])
        times = word_times(s)
        # gap 1.0..3.0 split 1:3 by characters
        self.assertEqual([round(t[1], 2) for t in times], [0.0, 1.0, 1.5, 3.0])
        self.assertEqual(round(times[2][2], 2), 3.0)

    def test_sentence_without_words_uses_its_text(self):
        s = sentence(1, 0.0, 2.0, [], text="ab cd")
        times = word_times(s)
        self.assertEqual([t[0] for t in times], ["ab", "cd"])
        self.assertEqual((times[0][1], times[1][2]), (0.0, 2.0))


class CaptionTests(unittest.TestCase):
    def test_cues_follow_the_output_clock_and_hold_at_most_max_words(self):
        pieces = make_pieces(clip("S0002", "S0002", 10.0, 12.0), EPISODE, 0.0)
        cues = caption_cues(pieces, EPISODE, max_words=3)
        self.assertEqual([c.text for c in cues], ["w2a w2b w2c", "w2d"])
        self.assertEqual((cues[0].start, cues[0].end), (0.0, 1.5))
        self.assertEqual((cues[1].start, cues[1].end), (1.5, 2.0))

    def test_a_cue_never_runs_across_two_sentences(self):
        a = timed_sentence(1, 0.0, ["one", "two"])
        b = timed_sentence(2, 1.0, ["three", "four"])
        pieces = make_pieces(clip("S0001", "S0002", 0.0, 2.0), [a, b], 0.0)
        self.assertEqual([c.text for c in caption_cues(pieces, [a, b], max_words=4)],
                         ["one two", "three four"])

    def test_a_long_pause_starts_a_new_cue(self):
        s = sentence(1, 0.0, 4.0, [word("a", 0.0, 0.5), word("b", 3.0, 3.5)])
        pieces = make_pieces(clip("S0001", "S0001", 0.0, 4.0), [s], 0.0)
        self.assertEqual([c.text for c in caption_cues(pieces, [s], max_words=4)], ["a", "b"])

    def test_words_trimmed_off_the_edges_are_not_captioned(self):
        pieces = make_pieces(clip("S0002", "S0002", 10.6, 12.0), EPISODE, 0.0)
        self.assertEqual(caption_cues(pieces, EPISODE, max_words=4)[0].text, "w2b w2c w2d")

    def test_cold_open_words_appear_twice_on_their_own_clock(self):
        cold = ColdOpen(sentence_id="S0003", start=20.0, end=22.0)
        pieces = make_pieces(clip("S0002", "S0003", 10.0, 22.0, cold), EPISODE, 0.0)
        cues = caption_cues(pieces, EPISODE, max_words=4)
        self.assertEqual(cues[0].text, "w3a w3b w3c w3d")
        self.assertEqual((cues[0].start, cues[0].end), (0.0, 2.0))
        self.assertEqual(cues[1].text, "w2a w2b w2c w2d")
        self.assertEqual(cues[1].start, 2.0)
        self.assertEqual((cues[-1].text, cues[-1].start), ("w3a w3b w3c w3d", 12.0))

    def test_arabic_text_is_kept_as_is_and_marked_right_to_left(self):
        s = timed_sentence(1, 0.0, ["أنا", "شايف", "إن", "الـ", "startup"])
        pieces = make_pieces(clip("S0001", "S0001", 0.0, 2.5), [s], 0.0)
        cues = caption_cues(pieces, [s], max_words=4)
        self.assertEqual(cues[0].text, "أنا شايف إن الـ")
        self.assertEqual(cues[0].direction, "rtl")
        self.assertEqual(cues[1].direction, "rtl")  # "startup" inside an Arabic sentence

    def test_a_cue_takes_the_direction_of_its_whole_sentence(self):
        # Real case: an Arabic sentence whose first few words are mostly English must not flip
        # to left-to-right for one caption and back for the next.
        s = timed_sentence(1, 0.0, ["لما", "parents", "الـ", "least", "من", "الـ", "testimonies",
                                    "بتتبعت", "لنا", "ان", "الولى"])
        pieces = make_pieces(clip("S0001", "S0001", 0.0, 5.5), [s], 0.0)
        self.assertEqual({c.direction for c in caption_cues(pieces, [s], max_words=4)}, {"rtl"})

    def test_direction_follows_most_letters(self):
        self.assertEqual(text_direction("الـ product ده حلو"), "rtl")
        self.assertEqual(text_direction("this is the يعني point"), "ltr")


class TitleTests(unittest.TestCase):
    def test_title_comes_from_the_model_and_sees_only_the_clip(self):
        fake = FakeModel({"TitleAnswer": [{"title": "إزاي تبدأ startup من غير فلوس"}]})
        plan = plan_clip(clip("S0002", "S0003", 10.0, 22.0), EPISODE, architecture="scorer",
                         video="v.mp4", video_offset=0.0, titler=LLMTitler(fake))
        self.assertEqual(plan.title, "إزاي تبدأ startup من غير فلوس")
        self.assertEqual(plan.title_model, "fake/test-model")
        prompt = fake.prompts[0][1]
        self.assertIn("w2a", prompt)
        self.assertNotIn("w5a", prompt)

    def test_no_title_is_allowed(self):
        fake = FakeModel({"TitleAnswer": [{"title": None}]})
        plan = plan_clip(clip("S0002", "S0003", 10.0, 22.0), EPISODE, "scorer", "v.mp4", 0.0,
                         titler=LLMTitler(fake))
        self.assertIsNone(plan.title)

    def test_a_failed_title_call_is_a_note_not_a_crash(self):
        fake = FakeModel({"TitleAnswer": [LLMError("bad answer")]})
        plan = plan_clip(clip("S0002", "S0003", 10.0, 22.0), EPISODE, "scorer", "v.mp4", 0.0,
                         titler=LLMTitler(fake))
        self.assertIsNone(plan.title)
        self.assertTrue(any("title" in n for n in plan.notes))

    def test_rate_limit_stops_the_run(self):
        fake = FakeModel({"TitleAnswer": [LLMRateLimitError("quota")]})
        with self.assertRaises(LLMRateLimitError):
            plan_clip(clip("S0002", "S0003", 10.0, 22.0), EPISODE, "scorer", "v.mp4", 0.0,
                      titler=LLMTitler(fake))

    def test_missing_video_is_a_note(self):
        plan = plan_clip(clip("S0002", "S0003", 10.0, 22.0), EPISODE, "scorer", None, 0.0)
        self.assertIsNone(plan.video)
        self.assertTrue(any("video" in n for n in plan.notes))


class RunTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ep = Path(self._tmp.name) / "ep"
        (self.ep / "stage1").mkdir(parents=True)
        (self.ep / "stage0").mkdir()
        (self.ep / "stage1" / "episode.json").write_text(
            json.dumps({"episode_id": "ep", "duration": 100.0}), encoding="utf-8")
        (self.ep / "stage1" / "transcript.json").write_text(
            json.dumps([s.model_dump() for s in EPISODE], ensure_ascii=False), encoding="utf-8")
        (self.ep / "stage0" / "source.json").write_text(json.dumps(
            {"video_for_render": "C:/videos/ep.mp4", "window": {"start": 60, "length": 300}}),
            encoding="utf-8")
        clips = [clip("S0002", "S0003", 10.0, 22.0).model_dump(),
                 clip("S0005", "S0006", 40.0, 52.0, clip_id="CLIP02").model_dump()]
        self.write("stage3/clips.json", {"episode_id": "ep", "clips": clips})
        self.write("stage3/direct/clips.json", {"episode_id": "ep", "architecture": "direct",
                                                "clips": clips[:1]})

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, rel, obj):
        path = self.ep / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")

    def read(self, rel):
        return json.loads((self.ep / rel).read_text(encoding="utf-8"))

    def test_writes_one_plan_per_clip_and_a_small_index(self):
        fake = FakeModel({"TitleAnswer": [{"title": "عنوان ١"}, {"title": "Title 2"}]})
        result = run_edit_plan(self.ep, "scorer", ask=fake)
        self.assertEqual(result["plans"], 2)
        plan = self.read("stage5/scorer/CLIP01.json")
        self.assertEqual(plan["title"], "عنوان ١")
        self.assertEqual(plan["video"], "C:/videos/ep.mp4")
        self.assertEqual(plan["video_offset"], 60.0)
        self.assertEqual(plan["pieces"][0]["video_start"], 70.0)
        index = self.read("stage5/scorer/index.json")
        self.assertEqual([c["clip_id"] for c in index["clips"]], ["CLIP01", "CLIP02"])
        self.assertTrue((self.ep / "stage5/scorer/model_calls.json").is_file())
        self.assertIn("عنوان", (self.ep / "stage5/scorer/CLIP01.json").read_text(encoding="utf-8"))

    def test_direct_architecture_reads_its_own_clips(self):
        result = run_edit_plan(self.ep, "direct", title=False)
        self.assertEqual(result["plans"], 1)
        self.assertTrue((self.ep / "stage5/direct/CLIP01.json").is_file())

    def test_no_stage0_means_no_video_and_no_offset(self):
        (self.ep / "stage0" / "source.json").unlink()
        run_edit_plan(self.ep, "scorer", title=False)
        plan = self.read("stage5/scorer/CLIP01.json")
        self.assertIsNone(plan["video"])
        self.assertEqual(plan["video_offset"], 0.0)

    def test_rate_limit_keeps_the_plans_already_made(self):
        fake = FakeModel({"TitleAnswer": [{"title": "t1"}, LLMRateLimitError("quota")]})
        result = run_edit_plan(self.ep, "scorer", ask=fake)
        self.assertEqual(result["plans"], 1)
        self.assertIn("rate limit", result["stopped"])


if __name__ == "__main__":
    unittest.main()
