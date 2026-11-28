import unittest
import json
from unittest.mock import patch

import numpy as np

from app.preprocessing.pitch import analyze_pitch


def tone(hz):
    return 0.3 * np.sin(2 * np.pi * hz * np.arange(16000) / 16000)


class PitchTests(unittest.TestCase):
    def test_constant_tone(self):
        result = analyze_pitch(tone(150))
        self.assertAlmostEqual(result['mean_pitch_hz'], 150, delta=2)
        self.assertLess(result['variation_percent'], 2)
        self.assertEqual(result['quality_status'], 'sufficient_coverage')
        print(f"150 Hz tone: measured {result['mean_pitch_hz']:.2f} Hz")

    def test_pitch_rise(self):
        result = analyze_pitch(np.concatenate([tone(150), tone(225)]))
        low = [f['pitch_hz'] for f in result['frames'] if 0.2 < f['time_seconds'] < 0.8 and f['pitch_hz']]
        high = [f['pitch_hz'] for f in result['frames'] if 1.2 < f['time_seconds'] < 1.8 and f['pitch_hz']]
        rise = 100 * (np.mean(high) / np.mean(low) - 1)
        self.assertAlmostEqual(rise, 50, delta=2)
        changes = [f['relative_change_percent'] for f in result['frames'] if f['pitch_hz']]
        self.assertAlmostEqual(float(np.mean(changes)), 0, places=5)
        print(f'150 to 225 Hz: measured rise {rise:.2f}%')

    def test_silence_and_empty(self):
        for audio in [np.zeros(16000), np.array([])]:
            result = analyze_pitch(audio)
            self.assertIsNone(result['mean_pitch_hz'])
            self.assertEqual(result['voiced_fraction'], 0)
            self.assertEqual(result['quality_status'], 'no_pitch')
            self.assertTrue(all(f['pitch_hz'] is None for f in result['frames']))

    def test_silence_does_not_lower_average(self):
        result = analyze_pitch(np.concatenate([np.zeros(16000), tone(150)]))
        self.assertAlmostEqual(result['mean_pitch_hz'], 150, delta=2)
        self.assertTrue(all(f['pitch_hz'] is None for f in result['frames'] if f['time_seconds'] < 0.9))

    def test_invalid_audio(self):
        for audio in [np.array([np.nan]), np.zeros((2, 100))]:
            with self.assertRaises(ValueError):
                analyze_pitch(audio)

    def test_short_voiced_section_has_limited_coverage(self):
        result = analyze_pitch(np.concatenate([np.zeros(16000 * 6), tone(150)]))
        self.assertEqual(result['quality_status'], 'limited_coverage')
        self.assertAlmostEqual(result['mean_pitch_hz'], 150, delta=2)
        self.assertLess(result['voiced_fraction'], 0.2)

    def test_pause_does_not_reduce_speech_coverage(self):
        result = analyze_pitch(np.concatenate([np.zeros(16000 * 6), tone(150)]), speech_intervals=[(6, 7)])
        self.assertLess(result['voiced_fraction'], 0.2)
        self.assertGreater(result['speech_pitch_coverage'], 0.9)
        self.assertEqual(result['quality_status'], 'sufficient_coverage')
        self.assertAlmostEqual(result['mean_pitch_hz'], 150, delta=2)

    def test_no_speech_intervals_excludes_tone(self):
        result = analyze_pitch(tone(150), speech_intervals=[])
        self.assertIsNone(result['mean_pitch_hz'])
        self.assertIsNone(result['speech_pitch_coverage'])
        self.assertEqual(result['quality_status'], 'no_pitch')

    def test_invalid_speech_intervals(self):
        for intervals in [[(2, 1)], [(-1, 2)], [(0, float('nan'))]]:
            with self.assertRaises(ValueError):
                analyze_pitch(tone(150), speech_intervals=intervals)

    def test_candidate_settings_on_known_tones(self):
        for seconds in [0.032, 0.064, 0.128]:
            result = analyze_pitch(tone(150), frame_seconds=seconds, minimum_voiced_probability=0.1)
            self.assertAlmostEqual(result['mean_pitch_hz'], 150, delta=2)

    def test_invalid_settings(self):
        for threshold in [-0.1, 1.1, float('nan')]:
            with self.assertRaises(ValueError):
                analyze_pitch(tone(150), minimum_voiced_probability=threshold)

    def test_raw_estimates_preserved_and_rejections_explained(self):
        # Five frames: accepted, low probability, quiet, no pitch, outside speech.
        with patch('app.preprocessing.pitch.librosa.pyin', return_value=(
            np.array([150., 180., 200., np.nan, 220.]),
            np.array([True, True, True, False, True]),
            np.array([.9, .2, .9, .1, .9]),
        )), patch('app.preprocessing.pitch.librosa.feature.rms', return_value=np.array([[.1, .1, 0., 0., .1]])):
            result = analyze_pitch(np.zeros(1600), speech_intervals=[(0, .08)])
        frames = result['frames']
        self.assertEqual(frames[0]['raw_pitch_hz'], 150)
        self.assertEqual(frames[0]['rejection_reasons'], [])
        self.assertEqual(frames[1]['raw_pitch_hz'], 180)
        self.assertIsNone(frames[1]['pitch_hz'])
        self.assertIn('low_voiced_probability', frames[1]['rejection_reasons'])
        self.assertIn('too_quiet', frames[2]['rejection_reasons'])
        self.assertIsNone(frames[3]['raw_pitch_hz'])
        self.assertIn('no_pitch_estimate', frames[3]['rejection_reasons'])
        self.assertIn('detector_unvoiced', frames[3]['rejection_reasons'])
        self.assertIn('outside_speech_interval', frames[4]['rejection_reasons'])
        self.assertEqual(result['mean_pitch_hz'], 150)
        self.assertEqual(result['raw_pitch_frame_count'], 4)
        self.assertEqual(result['rejected_frame_count'], 4)
        json.dumps(result, allow_nan=False)
