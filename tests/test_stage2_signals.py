"""Energy and reaction strength: plain code on Stage 1 signals."""

import unittest

from app.schemas.stage1 import Event
from app.stage2.signals import SignalIndex, percentile
from tests.helpers import make_data


class PercentileTests(unittest.TestCase):
    def test_percentile(self):
        values = [1, 2, 3, 4]
        self.assertEqual(percentile(values, 4), 87.5)  # midrank: 3 below + half of 1 equal
        self.assertEqual(percentile(values, 0), 0.0)
        self.assertEqual(percentile(values, 10), 100.0)
        self.assertIsNone(percentile([], 1))


class EnergyTests(unittest.TestCase):
    def setUp(self):
        self.data = make_data(20)
        self.signals = SignalIndex(self.data)

    def test_main_speaker_and_range(self):
        s = self.data.sentences
        energy = self.signals.energy(s[0].start, s[2].end)  # SPK1, SPK2, SPK1
        self.assertEqual(energy.speaker_id, "SPK1")
        self.assertTrue(0 <= energy.average_percentile <= 100)
        self.assertTrue(energy.average_percentile <= energy.peak_percentile)
        self.assertTrue(s[0].start <= energy.peak_time <= s[2].end)

    def test_louder_moment_scores_higher(self):
        s = self.data.sentences
        # make_data: loudness = -20 - (i % 5), so sentence 0 is the loudest of SPK1's
        loud = self.signals.energy(s[0].start, s[0].end)
        quiet = self.signals.energy(s[4].start, s[4].end)
        self.assertGreater(loud.average_percentile, quiet.average_percentile)

    def test_no_voice_points(self):
        energy = self.signals.energy(10_000, 10_001)
        self.assertIsNone(energy.average_percentile)
        self.assertIsNone(energy.speaker_id)


class ReactionStrengthTests(unittest.TestCase):
    def events(self, n):
        return [dict(event_id=f"E{k:04d}", type="laughter", start=10.0 * k, end=10.0 * k + 1 + k,
                     speaker_id="SPK1", confidence=None) for k in range(1, n + 1)]

    def test_strength_vs_own_reactions(self):
        signals = SignalIndex(make_data(40, events=self.events(4)))
        self.assertEqual(signals.reaction_strength("E0004"), 87.5)  # the longest of 4
        self.assertEqual(signals.reaction_strength("E0001"), 12.5)

    def test_too_few_events_gives_none(self):
        signals = SignalIndex(make_data(40, events=self.events(2)))
        self.assertIsNone(signals.reaction_strength("E0001"))
        self.assertIsNone(signals.reaction_strength("E9999"))


if __name__ == "__main__":
    unittest.main()
