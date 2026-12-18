"""The fast voice_points (binary search) must give exactly the same output as the old
version that scanned every interval. The old version is kept here as the reference."""
import math
import random
import unittest

import numpy as np

from app.stage1.build import SAMPLE_RATE, overlap, union, voice_points


def old_voice_points(audio, sentences, pitch_frames, turns, window=1.0):
    duration = len(audio) / SAMPLE_RATE
    speakers = sorted({t['speaker_id'] for t in turns})
    talk = {who: union([(t['start'], t['end']) for t in turns if t['speaker_id'] == who]) for who in speakers}
    mids = {who: [(w['start'] + w['end']) / 2 for s in sentences if s['speaker_id'] == who
                  for w in s['words'] if w['start'] is not None] for who in speakers}
    accepted = [(f['time_seconds'], f['pitch_hz']) for f in pitch_frames or [] if f.get('pitch_hz')]
    mean_hz = float(np.mean([hz for _, hz in accepted])) if accepted else None
    alone = {who: [] for who in speakers}
    for when, hz in accepted:
        active = [who for who in speakers if any(a <= when < b for a, b in talk[who])]
        if len(active) == 1:
            alone[active[0]].append((when, hz))
    points = []
    t = 0.0
    while t < duration:
        end = min(t + window, duration)
        for who in speakers:
            mine = overlap(talk[who], t, end)
            if sum(b - a for a, b in mine) < 0.2:
                continue
            chunk = np.concatenate([audio[int(a * SAMPLE_RATE):int(b * SAMPLE_RATE)] for a, b in mine])
            rms = float(np.sqrt(np.mean(chunk.astype(np.float64) ** 2))) if len(chunk) else 0.0
            centre = (t + end) / 2
            span = overlap(talk[who], max(0.0, centre - 1.5), min(duration, centre + 1.5))
            talking = sum(b - a for a, b in span)
            n_words = sum(any(a <= m < b for a, b in span) for m in mids[who])
            pitches = [hz for when, hz in alone[who] if t <= when < end]
            points.append({
                'speaker_id': who, 'start': round(t, 3), 'end': round(end, 3),
                'loudness': round(20 * math.log10(max(rms, 1e-10)), 2),
                'speaking_speed': round(n_words / talking, 3) if talking >= 0.5 else None,
                'pitch_variation': round(float(np.std(12 * np.log2(np.array(pitches) / mean_hz))), 3) if len(pitches) >= 5 else None,
                'confidence': None,
            })
        t += window
    return points


def fake_episode(seed, seconds=120):
    rng = random.Random(seed)
    audio = np.random.default_rng(seed).normal(0, 0.1, seconds * SAMPLE_RATE).astype(np.float32)
    turns, sentences, t = [], [], 0.0
    while t < seconds - 2:
        who = rng.choice(['SPK1', 'SPK2', 'SPK3'])
        end = min(seconds, t + rng.uniform(0.3, 8))
        turns.append({'speaker_id': who, 'start': round(t, 3), 'end': round(end, 3)})
        if rng.random() < 0.3:              # overlapping speech, and turns that touch
            turns.append({'speaker_id': rng.choice(['SPK1', 'SPK2']), 'start': round(end - 1, 3), 'end': round(end + 0.5, 3)})
        words, w = [], t
        while w < end - 0.2:
            words.append({'start': round(w, 3), 'end': round(w + 0.2, 3)} if rng.random() > 0.05 else {'start': None, 'end': None})
            w += rng.uniform(0.2, 0.6)
        sentences.append({'speaker_id': who, 'words': words})
        t = end + rng.choice([0, 0, rng.uniform(0, 3)])
    frames = [{'time_seconds': round(i * 0.02, 4), 'pitch_hz': rng.uniform(80, 300) if rng.random() < 0.6 else None}
              for i in range(seconds * 50)]
    return audio, sentences, frames, turns


class FastVoicePointsTests(unittest.TestCase):
    def test_same_output_as_old_scanning_version(self):
        for seed in range(5):
            audio, sentences, frames, turns = fake_episode(seed)
            new = voice_points(audio, sentences, frames, turns=turns)['points']
            self.assertEqual(new, old_voice_points(audio, sentences, frames, turns), f'seed {seed}')


if __name__ == '__main__':
    unittest.main()
