"""Offline tests for Stage 0 and the Stage 1 tools. Groq and YouTube are faked, so no
network or keys are needed; FFmpeg must be installed."""
import json
import math
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from app.stage0.ingest import ingest
from app.stage1 import build, transcribe, validate
from app.stage1.sound_events import events_from_probs, join_across_windows
from app.stage1.speakers import turns_from_pairs


def make_tone(path, seconds=25):
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', f'sine=frequency=220:duration={seconds}',
                    str(path)], check=True)


class FakeResp:
    def __init__(self, code, body=None, headers=None):
        self.status_code, self._body, self.headers, self.text = code, body or {}, headers or {}, json.dumps(body or {})
    def json(self):
        return self._body


class IngestTests(unittest.TestCase):
    def test_file_with_test_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'talk.wav'; make_tone(src)
            stage0 = ingest('ep', file=src, out=tmp, start=5, length=10)
            info = json.loads((stage0 / 'source.json').read_text(encoding='utf-8'))
            self.assertEqual(info['kind'], 'file')
            self.assertAlmostEqual(info['duration'], 10, delta=0.2)
            self.assertTrue((stage0 / 'audio.mp3').exists())

    def test_url_uses_downloader(self):
        with tempfile.TemporaryDirectory() as tmp:
            def fake_download(url, workdir):
                p = Path(workdir) / 'download.wav'; make_tone(p, 3)
                return p, {'title': 'Sample', 'uploader': 'Channel', 'duration': 3}
            stage0 = ingest('ep', url='https://youtu.be/x', out=tmp, downloader=fake_download)
            info = json.loads((stage0 / 'source.json').read_text(encoding='utf-8'))
            self.assertEqual((info['kind'], info['title']), ('youtube', 'Sample'))

    def test_needs_exactly_one_input(self):
        with self.assertRaises(ValueError):
            ingest('ep', out='x')


class ChunkTests(unittest.TestCase):
    def test_cut_moves_to_silence(self):
        chunks = transcribe.plan_chunks(1500, [{'start': 588, 'end': 600}], chunk_seconds=600)
        self.assertEqual(chunks[0], (0.0, 594.0))           # middle of the silence, not 600
        self.assertEqual(chunks[-1][1], 1500.0)
        self.assertTrue(all(a < b for a, b in chunks))

    def test_short_audio_is_one_chunk(self):
        self.assertEqual(transcribe.plan_chunks(300), [(0.0, 300.0)])


class GroqTests(unittest.TestCase):
    RESP = {'language': 'arabic',
            'segments': [{'start': 0.0, 'end': 2.0, 'text': 'وبعدين الـ startup', 'avg_logprob': -0.2},
                         {'start': 2.2, 'end': 3.0, 'text': 'قفلت.', 'avg_logprob': -0.5}],
            'words': [{'word': 'وبعدين', 'start': 0.0, 'end': 0.6}, {'word': 'الـ', 'start': 0.7, 'end': 0.9},
                      {'word': 'startup', 'start': 1.0, 'end': 1.8}, {'word': 'قفلت.', 'start': 2.2, 'end': 2.9}]}

    def test_normalize_nests_words_and_keeps_confidence_honest(self):
        r = transcribe.normalize_groq(self.RESP)
        self.assertEqual([len(s['words']) for s in r['segments']], [3, 1])
        self.assertAlmostEqual(r['segments'][0]['confidence'], math.exp(-0.2), places=3)
        self.assertIsNone(r['segments'][0]['words'][0]['probability'])     # Groq gives none: never invented

    def test_retries_after_rate_limit(self):
        calls, waits = [], []
        def post(*a, **k):
            calls.append(1)
            return FakeResp(429, headers={'retry-after': '7'}) if len(calls) == 1 else FakeResp(200, self.RESP)
        with tempfile.NamedTemporaryFile(suffix='.mp3') as f:
            out = transcribe.call_groq(f.name, api_key='k', post=post, sleep=waits.append)
        self.assertEqual((len(calls), waits), (2, [7.0]))
        self.assertEqual(out['language'], 'arabic')

    def test_chunks_are_shifted_merged_and_cached(self):
        with tempfile.TemporaryDirectory() as tmp:
            audio = Path(tmp) / 'a.mp3'; make_tone(audio, 25)
            seen = []
            def call(path, **kw):
                seen.append(path)
                return {'language': 'en', 'segments': [{'start': 0.5, 'end': 2.0, 'text': 'Hi there.', 'avg_logprob': -0.1}],
                        'words': [{'word': 'Hi', 'start': 0.5, 'end': 0.9}, {'word': 'there.', 'start': 1.0, 'end': 2.0}]}
            result, edges = transcribe.transcribe_groq(audio, duration=25, api_key='k', cache_dir=Path(tmp) / 'raw',
                                                       chunk_seconds=10, call=call)
            self.assertEqual(len(seen), len(edges) + 1)
            starts = [s['start'] for s in result['segments']]
            self.assertEqual(starts, sorted(starts))
            self.assertAlmostEqual(result['segments'][1]['start'], edges[0] + 0.5, places=3)
            again, _ = transcribe.transcribe_groq(audio, duration=25, api_key='k', cache_dir=Path(tmp) / 'raw',
                                                  chunk_seconds=10, call=call)
            self.assertEqual(len(seen), len(edges) + 1)        # second run used the cache, no new calls
            self.assertEqual(again, result)


class SpeakerAndEventTests(unittest.TestCase):
    def test_labels_in_order_of_first_speech(self):
        turns = turns_from_pairs([(5, 9, 'B'), (0, 5, 'A'), (8.5, 12, 'A')])
        self.assertEqual([t['speaker_id'] for t in turns], ['SPK1', 'SPK2', 'SPK1'])
        self.assertLess(turns[2]['start'], turns[1]['end'])   # overlap kept as crossing turns

    def test_events_from_probabilities(self):
        probs = np.zeros(200); probs[50:90] = 0.9; probs[93:120] = 0.8; probs[150:152] = 0.9
        ev = events_from_probs(probs, fps=100, kind='laughter')
        self.assertEqual(len(ev), 1)                          # short gap joined, 0.02 s blip dropped
        self.assertEqual((ev[0]['start'], ev[0]['end']), (0.5, 1.2))
        self.assertIsNone(ev[0]['speaker_id'])

    def test_event_split_by_window_is_joined(self):
        a = {'event_id': None, 'type': 'music', 'start': 58.0, 'end': 60.0, 'speaker_id': None, 'confidence': 0.8}
        b = dict(a, start=60.0, end=63.0, confidence=0.6)
        self.assertEqual(len(join_across_windows([a, b])), 1)

    def test_build_with_real_speakers_and_events(self):
        result = {'language': 'ar', 'segments': [
            {'confidence': 0.8, 'words': [{'word': 'Question?', 'start': 0.2, 'end': 1.0, 'probability': None}]},
            {'confidence': 0.7, 'words': [{'word': 'Answer.', 'start': 4.0, 'end': 5.0, 'probability': None}]}]}
        audio = (0.3 * np.sin(2 * np.pi * 150 * np.arange(6 * build.SAMPLE_RATE) / build.SAMPLE_RATE)).astype(np.float32)
        turns = [{'speaker_id': 'SPK1', 'start': 0.0, 'end': 2.0, 'confidence': None},
                 {'speaker_id': 'SPK2', 'start': 3.5, 'end': 5.5, 'confidence': None}]
        laugh = [{'event_id': None, 'type': 'laughter', 'start': 5.0, 'end': 5.8, 'speaker_id': None, 'confidence': 0.7}]
        with tempfile.TemporaryDirectory() as tmp:
            folder = build.build_episode('ep', result, audio, tmp, speaker_turns=turns, sound_events=laugh, chunk_edges=[3.0])
            sents = json.loads((folder / 'transcript.json').read_text(encoding='utf-8'))
            self.assertEqual([s['speaker_id'] for s in sents], ['SPK1', 'SPK2'])
            self.assertEqual(sents[0]['confidence'], 0.8)        # from the segment, since words have none
            ep = json.loads((folder / 'episode.json').read_text(encoding='utf-8'))
            self.assertNotIn('laughter_detection', ep['not_implemented'])
            self.assertEqual(ep['chunk_edges'], [3.0])
            voice = json.loads((folder / 'voice.json').read_text(encoding='utf-8'))
            self.assertEqual(set(voice['speaker_averages']), {'SPK1', 'SPK2'})
            report = validate.validate(folder)
            self.assertEqual([c for c in report['checks'] if c['status'] == 'fail'], [])


if __name__ == '__main__':
    unittest.main()


class RealRunRegressionTests(unittest.TestCase):
    """Bugs found by the Stage 1 checks on the first real Groq run (28 Nov 2026)."""

    def test_overlapping_segments_keep_words_in_time_order(self):
        resp = {'segments': [{'start': 0.0, 'end': 2.0, 'text': 'a', 'avg_logprob': -0.1},
                             {'start': 1.8, 'end': 4.0, 'text': 'b', 'avg_logprob': -0.1}],
                'words': [{'word': 'one', 'start': 0.1, 'end': 0.5}, {'word': 'two', 'start': 1.7, 'end': 2.0},
                          {'word': 'three.', 'start': 2.1, 'end': 3.0}]}
        r = transcribe.normalize_groq(resp)
        flat = [w['start'] for s in r['segments'] for w in s['words']]
        self.assertEqual(flat, sorted(flat))
        sents = build.build_sentences(r)
        for s in sents:
            self.assertTrue(all(s['start'] <= w['start'] and w['end'] <= s['end'] for w in s['words']))

    def test_times_past_the_end_are_clamped(self):
        r = {'segments': [{'start': 299.5, 'end': 300.4, 'words': [{'word': 'x', 'start': 299.9, 'end': 300.4, 'probability': None}]}]}
        transcribe.clamp(r, 300.0)
        self.assertEqual(r['segments'][0]['words'][0]['end'], 300.0)

    def test_punctuated_transcript_does_not_split_at_segment_ends(self):
        seg = lambda words: {'confidence': 0.8, 'words': [{'word': w, 'start': a, 'end': b, 'probability': None} for w, a, b in words]}
        r = {'segments': [seg([('Hello', 0, .4), ('there.', .4, .8)]), seg([('It', 1.0, 1.2)]),
                          seg([('depends.', 1.2, 1.7)]), seg([('Okay.', 2.0, 2.3)])]}
        self.assertEqual([s['text'] for s in build.build_sentences(r)], ['Hello there.', 'It depends.', 'Okay.'])
