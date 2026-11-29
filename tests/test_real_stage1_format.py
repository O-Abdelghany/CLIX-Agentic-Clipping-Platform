"""Matches the real Stage 1 output in the team repo: pitch can be missing (null) on
seconds with no voiced sound, so voice measurements may be null."""

import unittest

from app.stage2.prep import load_stage1
from app.stage2.signals import SignalIndex
from tests.helpers import FixtureCopy


class NullMeasurementTests(unittest.TestCase):
    def setUp(self):
        self.fx = FixtureCopy()
        self.addCleanup(self.fx.cleanup)

    def test_null_pitch_and_loudness_load_and_score(self):
        voice = self.fx.read("voice.json")
        voice["points"][0]["pitch_variation"] = None
        voice["points"][1]["loudness"] = None
        voice["speaker_averages"]["SPK1"]["pitch_variation"] = None
        self.fx.write("voice.json", voice)
        data, report = load_stage1(self.fx.episode)
        self.assertTrue(report.ok, report.summary())
        energy = SignalIndex(data).energy(0.0, 10.0)
        self.assertIsNotNone(energy.average_percentile)


if __name__ == "__main__":
    unittest.main()


class ZeroLengthTests(unittest.TestCase):
    """Whisper sometimes gives a word no length (start == end). The Stage 1 team's own check
    allows it, so ours reports it as a warning; end before start is still an error."""

    def setUp(self):
        self.fx = FixtureCopy()
        self.addCleanup(self.fx.cleanup)

    def test_zero_length_word_is_a_warning(self):
        t = self.fx.read("transcript.json")
        w = t[0]["words"][1]
        w["end"] = w["start"]
        self.fx.write("transcript.json", t)
        data, report = load_stage1(self.fx.episode)
        self.assertTrue(report.ok, report.summary())
        self.assertTrue(any(p.check == 3 and p.level == "warning" for p in report.problems))

    def test_end_before_start_is_still_an_error(self):
        t = self.fx.read("transcript.json")
        w = t[0]["words"][1]
        w["end"] = w["start"] - 0.1
        self.fx.write("transcript.json", t)
        _, report = load_stage1(self.fx.episode)
        self.assertFalse(report.ok)
