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

    def test_arabic_punctuation_and_digits_are_not_arabic_letters(self):
        self.assertEqual(detect_language('What do you see؟'), 'en')
        self.assertEqual(detect_language('Covid، then ٣'), 'en')
        self.assertIsNone(detect_language('30%؟'))
        self.assertEqual(detect_language('والـ 70%؟'), 'ar')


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

    def _checks(self, edit, edges=()):
        result = whisper([[('Hello', 0.1, 0.5), ('there.', 0.5, 1.0)], [('Bye', 4.0, 4.5), ('now.', 4.5, 5.0)]])
        with tempfile.TemporaryDirectory() as tmp:
            stage1 = Path(build_episode('ep', result, tone_with_gap(), tmp, chunk_edges=edges))
            for name in ('transcript', 'speakers', 'voice', 'events'):
                path = stage1 / f'{name}.json'
                data = json.loads(path.read_text(encoding='utf-8'))
                edit(name, data)
                path.write_text(json.dumps(data), encoding='utf-8')
            return {c['number']: c for c in validate(stage1)['checks']}

    def test_checks_2_3_9_10_11_notice_bad_data(self):
        def zero(name, d):
            if name == 'transcript':
                d[0]['words'][0]['end'] = d[0]['words'][0]['start']
        self.assertEqual(self._checks(zero)[3]['status'], 'fail')

        def wrong_language(name, d):
            if name == 'transcript':
                d[0]['language'] = 'fr'
        self.assertEqual(self._checks(wrong_language)[2]['status'], 'fail')

        def lost_points(name, d):
            if name == 'voice':
                d['points'] = []
        self.assertEqual(self._checks(lost_points)[9]['status'], 'fail')

        def split_event(name, d):
            if name == 'events':
                d[:] = [{'event_id': f'E{i}', 'type': 'laughter', 'start': a, 'end': b, 'speaker_id': None, 'confidence': .5}
                        for i, (a, b) in enumerate([(1.0, 2.0), (2.05, 3.0)])]
        self.assertEqual(self._checks(split_event)[11]['status'], 'fail')

        def unfinished(name, d):
            if name == 'transcript':
                d[0]['text'] = 'Hello there'
        self.assertEqual(self._checks(unfinished, edges=[1.1])[10]['status'], 'warn')
        self.assertEqual(self._checks(lambda n, d: None, edges=[2.5])[10]['status'], 'pass')   # cut in a silence

    def test_tools_list_names_versions(self):
        result = whisper([[('Hello', 0.1, 0.5), ('there.', 0.5, 1.0)]])
        with tempfile.TemporaryDirectory() as tmp:
            ep = json.loads((build_episode('ep', result, tone_with_gap(), tmp) / 'episode.json').read_text(encoding='utf-8'))
        self.assertIn('numpy ' + np.__version__, ep['tools']['voice'])

    def _check18(self, sentences):
        result = whisper([[('Hello', 0.1, 0.5), ('there.', 0.5, 1.0)]])
        with tempfile.TemporaryDirectory() as tmp:
            stage1 = Path(build_episode('ep', result, tone_with_gap(), tmp))
            (stage1 / 'transcript.json').write_text(json.dumps([
                {'sentence_id': f'S{i:04d}', 'speaker_id': 'SPK1', 'start': a, 'end': b, 'text': 'x',
                 'language': lang, 'confidence': c, 'words': []}
                for i, (lang, a, b, c) in enumerate(sentences, 1)]), encoding='utf-8')
            return next(c for c in validate(stage1)['checks'] if c['number'] == 18)

    def test_long_low_confidence_english_in_arabic_episode_is_flagged(self):
        check = self._check18([('ar', 0, 5, .8), ('mixed', 5, 10, .8), ('mixed', 10, 15, .8),
                               ('en', 15, 20, .63), ('en', 20, 27, .63)])
        self.assertEqual(check['status'], 'warn')
        self.assertIn('S0004-S0005', check['details'][0])

    def test_normal_english_is_not_flagged_as_translation(self):
        arabic = [('ar', 0, 5, .8), ('mixed', 5, 10, .8), ('ar', 10, 15, .8)]
        for extra in ([('en', 15, 27, .85)],       # long but confident
                      [('en', 15, 18, .63)]):      # unsure but short
            self.assertEqual(self._check18(arabic + extra)['status'], 'pass')
        self.assertEqual(self._check18([('en', 0, 20, .6)])['status'], 'pass')   # English episode

    def test_missing_file_stops_early(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = validate(tmp)
            self.assertTrue(report['stopped_early'])
            self.assertEqual(report['checks'][0]['status'], 'fail')


if __name__ == '__main__':
    unittest.main()
