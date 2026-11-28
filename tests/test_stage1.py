import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from app.stage1.build import SAMPLE_RATE, build_episode, build_sentences, detect_language, silence_events
from app.stage1.validate import validate


def whisper(words_per_segment):
    """A fake Whisper result: list of segments, each a list of (word, start, end)."""
    return {'language': 'en', 'segments': [
        {'words': [{'word': ' ' + w, 'start': s, 'end': e, 'probability': 0.9} for w, s, e in seg]}
        for seg in words_per_segment]}


def tone_with_gap(seconds=6.0, gap=(2.0, 3.5)):
    t = np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    audio = 0.3 * np.sin(2 * np.pi * 150 * t)
    audio[int(gap[0] * SAMPLE_RATE):int(gap[1] * SAMPLE_RATE)] = 0
    return audio.astype(np.float32)


class SentenceTests(unittest.TestCase):
    def test_split_on_punctuation_inside_one_segment(self):
        result = whisper([[('Hello', 0.0, 0.4), ('there.', 0.4, 0.8), ('How', 1.0, 1.2), ('are', 1.2, 1.4), ('you?', 1.4, 1.8)]])
        sentences = build_sentences(result)
        self.assertEqual([s['text'] for s in sentences], ['Hello there.', 'How are you?'])
        self.assertEqual([s['sentence_id'] for s in sentences], ['S0001', 'S0002'])
        self.assertEqual((sentences[1]['start'], sentences[1]['end']), (1.0, 1.8))

    def test_segment_without_punctuation_ends_a_sentence(self):
        # Arabic output often has no punctuation; each segment becomes a sentence.
        result = whisper([[('وبعدين', 0.0, 0.5), ('الـ', 0.5, 0.7)], [('startup', 0.8, 1.2), ('دي', 1.2, 1.4)]])
        self.assertEqual(len(build_sentences(result)), 2)

    def test_language_tags(self):
        self.assertEqual(detect_language('وبعدين الـ startup دي قفلت'), 'mixed')
        self.assertEqual(detect_language('Hello'), 'en')
        self.assertEqual(detect_language('أهلا'), 'ar')
        self.assertIsNone(detect_language('123'))


class SilenceTests(unittest.TestCase):
    def test_finds_known_gap(self):
        events = silence_events(tone_with_gap())
        self.assertEqual(len(events), 1)
        self.assertAlmostEqual(events[0]['start'], 2.0, delta=0.06)
        self.assertAlmostEqual(events[0]['end'], 3.5, delta=0.06)

    def test_short_pause_is_not_reported(self):
        self.assertEqual(silence_events(tone_with_gap(gap=(2.0, 2.3))), [])


class EpisodeTests(unittest.TestCase):
    def test_build_then_validate_passes(self):
        result = whisper([[('Hello', 0.1, 0.5), ('there.', 0.5, 1.0)], [('Bye', 4.0, 4.5), ('now.', 4.5, 5.0)]])
        with tempfile.TemporaryDirectory() as tmp:
            stage1 = build_episode('ep_test', result, tone_with_gap(), tmp)
            report = validate(stage1)
            failed = [c for c in report['checks'] if c['status'] == 'fail']
            self.assertEqual(failed, [])
            events = json.loads((Path(stage1) / 'events.json').read_text(encoding='utf-8'))
            self.assertEqual(events[0]['event_id'], 'E0001')
            episode = json.loads((Path(stage1) / 'episode.json').read_text(encoding='utf-8'))
            self.assertIn('laughter_detection', episode['not_implemented'])

    def test_validator_catches_broken_data(self):
        result = whisper([[('Hello', 0.1, 0.5), ('there.', 0.5, 1.0)]])
        with tempfile.TemporaryDirectory() as tmp:
            stage1 = Path(build_episode('ep_bad', result, tone_with_gap(), tmp))
            sentences = json.loads((stage1 / 'transcript.json').read_text(encoding='utf-8'))
            sentences[0]['confidence'] = 1.7          # breaks check 5
            sentences[0]['speaker_id'] = 'SPK9'       # breaks check 6
            sentences[0]['words'][0]['start'] = -3.0  # breaks checks 3 and 7
            (stage1 / 'transcript.json').write_text(json.dumps(sentences), encoding='utf-8')
            status = {c['number']: c['status'] for c in validate(stage1)['checks']}
            for number in (3, 5, 6, 7):
                self.assertEqual(status[number], 'fail', number)

    def test_missing_file_stops_early(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = validate(tmp)
            self.assertTrue(report['stopped_early'])
            self.assertEqual(report['checks'][0]['status'], 'fail')


if __name__ == '__main__':
    unittest.main()
