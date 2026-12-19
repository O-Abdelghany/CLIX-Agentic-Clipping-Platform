"""Checks 3-9. Each test breaks one thing in a copy of the fixture."""

import unittest

from app.stage2.prep import load_stage1
from tests.helpers import FixtureCopy


class RuleCheckTests(unittest.TestCase):
    def setUp(self):
        self.fx = FixtureCopy()

    def tearDown(self):
        self.fx.cleanup()

    def edit(self, name, change):
        obj = self.fx.read(name)
        change(obj)
        self.fx.write(name, obj)

    def problems(self):
        data, report = load_stage1(self.fx.episode)
        self.assertIsNotNone(data, report.summary())
        return report, {(p.check, p.level, p.item_id) for p in report.problems}

    def test_end_before_start(self):
        self.edit("speakers.json", lambda t: t[0].update(start=12.0))
        report, found = self.problems()
        self.assertIn((3, "error", "T0001"), found)
        self.assertFalse(report.ok)

    def test_time_past_duration(self):
        self.edit("events.json", lambda e: e[2].update(end=61.0))
        _, found = self.problems()
        self.assertIn((3, "error", "E0003"), found)

    def test_small_overshoot_is_trimmed_with_a_warning(self):
        # Real case: pyannote ended the last turn 0.09 s after the audio ended.
        duration = self.fx.read("episode.json")["duration"]
        last = len(self.fx.read("speakers.json")) - 1
        self.edit("speakers.json", lambda t: t[last].update(end=duration + 0.09))
        data, report = load_stage1(self.fx.episode)
        found = {(p.check, p.level) for p in report.problems}
        self.assertTrue(report.ok, report.summary())
        self.assertIn((3, "warning"), found)
        self.assertEqual(data.turns[last].end, duration)
        self.assertEqual(self.fx.read("speakers.json")[last]["end"], duration + 0.09)  # file untouched

    def test_half_timed_word(self):
        self.edit("transcript.json", lambda s: s[0]["words"][0].update(start=99.0, end=None))
        report, found = self.problems()
        self.assertIn((3, "error", "S0001"), found)

    def test_bad_duration(self):
        for bad in ("Infinity", "0", "NaN"):
            with self.subTest(duration=bad):
                (self.fx.stage1 / "episode.json").write_text(
                    '{"episode_id": "x", "duration": %s, "chunk_edges": [30.0]}' % bad,
                    encoding="utf-8")
                report, found = self.problems()
                self.assertEqual([p.item_id for p in report.errors], ["episode.json"])
                self.assertEqual(report.errors[0].check, 3)

    def test_duplicate_sentence_id(self):
        self.edit("transcript.json", lambda s: s[4].update(sentence_id="S0004"))
        _, found = self.problems()
        self.assertIn((4, "error", "S0004"), found)

    def test_sentences_out_of_order(self):
        self.edit("transcript.json", lambda s: s.insert(0, s.pop(3)))
        _, found = self.problems()
        self.assertIn((4, "error", "S0001"), found)

    def test_confidence_out_of_range(self):
        self.edit("transcript.json", lambda s: s[0].update(confidence=1.2))
        self.edit("events.json", lambda e: e[0].update(confidence=-0.1))
        self.edit("speakers.json", lambda t: t[0].update(confidence=float("nan")))
        _, found = self.problems()
        self.assertIn((5, "error", "S0001"), found)
        self.assertIn((5, "error", "E0001"), found)
        self.assertIn((5, "error", "T0001"), found)

    def test_word_confidence_out_of_range(self):
        self.edit("transcript.json", lambda s: s[0]["words"][0].update(confidence=7))
        _, found = self.problems()
        self.assertIn((5, "error", "S0001"), found)

    def test_null_confidence_ok(self):
        report, found = self.problems()
        self.assertFalse([f for f in found if f[0] == 5])

    def test_unknown_speaker(self):
        self.edit("transcript.json", lambda s: s[0].update(speaker_id="SPK9"))
        self.edit("events.json", lambda e: e[0].update(speaker_id="SPK7"))
        self.edit("voice.json", lambda v: v["speaker_averages"].update(SPK8={"loudness": -20.0}))
        _, found = self.problems()
        self.assertIn((6, "error", "S0001"), found)
        self.assertIn((6, "error", "E0001"), found)
        self.assertIn((6, "error", "SPK8"), found)

    def test_word_outside_sentence(self):
        self.edit("transcript.json", lambda s: s[0]["words"][-1].update(end=4.5))
        _, found = self.problems()
        self.assertIn((7, "error", "S0001"), found)

    def test_untimed_word_only_warns(self):
        report, found = self.problems()
        self.assertTrue(report.ok, report.summary())
        self.assertIn((8, "warning", None), found)
        msg = [p.message for p in report.problems if p.check == 8][0]
        self.assertIn("1 word", msg)
        self.assertIn("S0003", msg)

    def test_voice_unit_missing(self):
        self.edit("voice.json", lambda v: v["units"].pop("pitch_variation"))
        report, found = self.problems()
        self.assertIn((9, "error", "voice.json"), found)

    def test_voice_sparse_points_warns(self):
        self.edit("voice.json", lambda v: v.update(points=v["points"][::4]))
        report, found = self.problems()
        self.assertTrue(report.ok, report.summary())
        self.assertIn((9, "warning", "SPK1"), found)

    def test_bad_language_value(self):
        self.edit("transcript.json", lambda s: s[0].update(language="arabic"))
        self.edit("events.json", lambda e: e[0].update(type="applause"))
        _, found = self.problems()
        self.assertIn((2, "error", "S0001"), found)
        self.assertIn((2, "error", "E0001"), found)

    def test_empty_lists_ok(self):
        for name in ("transcript.json", "events.json"):
            self.fx.write(name, [])
        self.edit("voice.json", lambda v: v.update(points=[]))
        report, _ = self.problems()
        self.assertTrue(report.ok, report.summary())


if __name__ == "__main__":
    unittest.main()
