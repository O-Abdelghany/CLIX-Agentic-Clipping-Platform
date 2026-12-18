"""Stage 1 (Video Analysis): write the five Stage 1 files for one episode.

Follows the "CLIX: What Stage 1 must deliver" doc:
    episodes/<episode_id>/stage1/
        episode.json     episode ID, length, tools used, chunk edges
        transcript.json  sentences and words
        speakers.json    who speaks when
        voice.json       loudness, speaking speed, pitch variation (~1 point/second)
        events.json      silence (laughter and music: not implemented yet)

Stage 1 measures; it does not interpret. Anything not measured yet is written
as an empty list or null and listed under "not_implemented" in episode.json,
so later stages never read an invented value.
"""
import argparse
import bisect
import json
import math
import re
import subprocess
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000
PAUSE_ENDS_SENTENCE = 1.2   # seconds of silence that end a sentence when there is no full stop
SENTENCE_END = re.compile(r'[.!?؟…]["\')\]]*$')
ARABIC = re.compile(r'[ؠ-ؿف-يٮ-ۓ]')   # letters only, not ؟ ، or digits
LATIN = re.compile(r'[A-Za-z]')


def decode_audio(path):
    """Decode any audio/video file to mono 16 kHz float32 with FFmpeg."""
    result = subprocess.run(
        ['ffmpeg', '-v', 'error', '-i', str(path), '-vn', '-ac', '1',
         '-ar', str(SAMPLE_RATE), '-f', 'f32le', 'pipe:1'],
        capture_output=True)
    if result.returncode:
        raise RuntimeError('Audio decoding failed: ' + result.stderr.decode(errors='replace'))
    return np.frombuffer(result.stdout, dtype='<f4').copy()


def detect_language(text):
    has_ar, has_en = bool(ARABIC.search(text)), bool(LATIN.search(text))
    if has_ar and has_en:
        return 'mixed'
    if has_ar:
        return 'ar'
    if has_en:
        return 'en'
    return None


def _clean_conf(value):
    if value is None or not math.isfinite(value):
        return None
    return round(min(max(float(value), 0.0), 1.0), 4)


def build_sentences(whisper_result):
    """Group Whisper words into sentences.

    A sentence ends at punctuation (. ! ? ؟). Whisper often drops punctuation
    in Arabic, so a Whisper segment that has no sentence-ending punctuation
    also ends a sentence at its own end.
    """
    sentences, current = [], []

    def close():
        if not current:
            return
        timed = [w for w in current if w['start'] is not None]
        text = ' '.join(w['text'] for w in current)
        confs = [w['confidence'] for w in current if w['confidence'] is not None]
        if not confs:   # e.g. Groq: no word confidence, use Whisper's segment confidence instead
            confs = [w['_seg'] for w in current if w.get('_seg') is not None]
        for w in current:
            w.pop('_seg', None)
        sentences.append({
            'sentence_id': None,
            'speaker_id': 'SPK1',
            'start': min(w['start'] for w in timed) if timed else None,
            'end': max(w['end'] for w in timed) if timed else None,
            'text': text,
            'language': detect_language(text),
            'confidence': round(float(np.mean(confs)), 4) if confs else None,
            'words': list(current),
        })
        current.clear()

    segments = whisper_result.get('segments', [])
    # If most segments end with punctuation, trust punctuation (plus long pauses) to end
    # sentences. Otherwise (e.g. Arabic without punctuation) each segment ends a sentence.
    punct = sum(1 for seg in segments if seg.get('words') and SENTENCE_END.search(seg['words'][-1].get('word', '').strip()))
    use_punctuation = bool(segments) and punct / len(segments) >= 0.3
    last_end = None
    for segment in segments:
        words = segment.get('words') or []
        segment_has_punct = any(SENTENCE_END.search(w.get('word', '').strip()) for w in words)
        for word in words:
            text = word.get('word', '').strip()
            if not text:
                continue
            start, end = word.get('start'), word.get('end')
            if start is not None and end is not None and round(float(end), 3) <= round(float(start), 3):
                start = end = None      # no length: the tool did not really time it, so do not pretend
            if use_punctuation and current and start is not None and last_end is not None and start - last_end > PAUSE_ENDS_SENTENCE:
                close()
            current.append({
                'text': text,
                'start': round(float(start), 3) if start is not None else None,
                'end': round(float(end), 3) if end is not None else None,
                'confidence': _clean_conf(word.get('probability')),
                '_seg': _clean_conf(segment.get('confidence')),
            })
            if end is not None:
                last_end = float(end)
            if SENTENCE_END.search(text):
                close()
        if not use_punctuation and not segment_has_punct:
            close()
    close()
    for i, sentence in enumerate(sentences, 1):
        sentence['sentence_id'] = f'S{i:04d}'
    return sentences


def speech_turns(sentences, gap=1.5):
    """Placeholder speaker turns: one speaker, a new turn after a pause > gap s.

    Real speaker labeling (diarization) is not implemented yet, so every turn
    is SPK1 with confidence null.
    """
    turns = []
    for s in sentences:
        if s['start'] is None:
            continue
        if turns and s['start'] - turns[-1]['end'] <= gap:
            turns[-1]['end'] = s['end']
        else:
            turns.append({'turn_id': None, 'speaker_id': 'SPK1',
                          'start': s['start'], 'end': s['end'], 'confidence': None})
    for i, t in enumerate(turns, 1):
        t['turn_id'] = f'T{i:04d}'
    return turns


def speaker_at(turns, start, end):
    """The speaker who talks the most between start and end (None if nobody does)."""
    best, best_overlap = None, 0.0
    for t in turns:
        overlap = min(end, t['end']) - max(start, t['start'])
        if overlap > best_overlap:
            best, best_overlap = t['speaker_id'], overlap
    return best


def assign_speakers(sentences, turns):
    """Give each sentence the speaker who talks most during it; nearest turn if none overlaps."""
    for s in sentences:
        if s['start'] is None or not turns:
            continue
        who = speaker_at(turns, s['start'], s['end'])
        if who is None:
            mid = (s['start'] + s['end']) / 2
            who = min(turns, key=lambda t: min(abs(t['start'] - mid), abs(t['end'] - mid)))['speaker_id']
        s['speaker_id'] = who
    return sentences


def frame_db(audio, frame_seconds=0.05):
    """Loudness per frame in dBFS (0 = full scale; quieter is more negative)."""
    n = max(1, int(SAMPLE_RATE * frame_seconds))
    count = len(audio) // n
    if count == 0:
        return np.array([]), frame_seconds
    frames = audio[:count * n].reshape(count, n)
    rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1))
    return 20 * np.log10(np.maximum(rms, 1e-10)), frame_seconds


def silence_events(audio, threshold_db=-45.0, min_seconds=0.5):
    """Stretches quieter than threshold_db for at least min_seconds.

    Reported with their real length and not trimmed; Stage 6 decides trimming.
    """
    db, step = frame_db(audio)
    quiet = db < threshold_db
    events, start = [], None
    for i, q in enumerate(list(quiet) + [False]):
        if q and start is None:
            start = i
        elif not q and start is not None:
            if (i - start) * step >= min_seconds:
                events.append({'event_id': None, 'type': 'silence',
                               'start': round(start * step, 3), 'end': round(i * step, 3),
                               'speaker_id': None, 'confidence': None})
            start = None
    return events


def overlap(intervals, start, end):
    """The parts of `intervals` that fall between start and end."""
    return [(max(a, start), min(b, end)) for a, b in intervals if min(b, end) > max(a, start)]


class Sorted:
    """Fast lookups in intervals that are sorted and do not touch (the output of union).
    Gives the same answers as overlap() and `any(a <= x < b ...)`, without scanning every interval."""

    def __init__(self, intervals):
        self.items = list(intervals)
        self.starts = [a for a, _ in self.items]
        self.ends = [b for _, b in self.items]

    def overlap(self, start, end):
        lo, hi = bisect.bisect_right(self.ends, start), bisect.bisect_left(self.starts, end)
        return overlap(self.items[lo:hi], start, end)

    def contains(self, x):
        i = bisect.bisect_right(self.starts, x) - 1
        return i >= 0 and x < self.ends[i]


def union(intervals):
    """Join intervals that touch or cross."""
    out = []
    for a, b in sorted(intervals):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [tuple(x) for x in out]


def voice_points(audio, sentences, pitch_frames=None, window=1.0, turns=None):
    """About one point per second for EACH speaker while that speaker is talking.

    loudness: dBFS of the part of the window where this speaker talks (during an
        overlap the other voice is in it too; one microphone cannot separate them).
    speaking_speed: this speaker's words per second of their own talking time, over
        a 3-second span centred on the window; null under 0.5 s of talking.
    pitch_variation: standard deviation of accepted pitch in semitones relative to
        the episode mean, only where this speaker talks alone; null when fewer than
        5 accepted pitch frames.
    """
    duration = len(audio) / SAMPLE_RATE
    turns = turns or speech_turns(sentences)
    speakers = sorted({t['speaker_id'] for t in turns})
    # Lookups use bisect (binary search) on sorted lists: same numbers as scanning, ~50x faster on 2 h.
    talk = {who: Sorted(union([(t['start'], t['end']) for t in turns if t['speaker_id'] == who])) for who in speakers}
    mids = {who: sorted((w['start'] + w['end']) / 2 for s in sentences if s['speaker_id'] == who
                        for w in s['words'] if w['start'] is not None) for who in speakers}

    accepted = [(f['time_seconds'], f['pitch_hz']) for f in pitch_frames or [] if f.get('pitch_hz')]
    mean_hz = float(np.mean([hz for _, hz in accepted])) if accepted else None
    alone = {who: [] for who in speakers}
    for when, hz in accepted:
        active = [who for who in speakers if talk[who].contains(when)]
        if len(active) == 1:
            alone[active[0]].append((when, hz))
    alone_times = {who: [when for when, _ in alone[who]] for who in speakers}

    points = []
    t = 0.0
    while t < duration:
        end = min(t + window, duration)
        for who in speakers:
            mine = talk[who].overlap(t, end)
            if sum(b - a for a, b in mine) < 0.2:
                continue
            chunk = np.concatenate([audio[int(a * SAMPLE_RATE):int(b * SAMPLE_RATE)] for a, b in mine])
            rms = float(np.sqrt(np.mean(chunk.astype(np.float64) ** 2))) if len(chunk) else 0.0
            centre = (t + end) / 2
            span = talk[who].overlap(max(0.0, centre - 1.5), min(duration, centre + 1.5))
            talking = sum(b - a for a, b in span)
            n_words = sum(bisect.bisect_left(mids[who], b) - bisect.bisect_left(mids[who], a) for a, b in span)
            times = alone_times[who]
            pitches = [hz for _, hz in alone[who][bisect.bisect_left(times, t):bisect.bisect_left(times, end)]]
            points.append({
                'speaker_id': who, 'start': round(t, 3), 'end': round(end, 3),
                'loudness': round(20 * math.log10(max(rms, 1e-10)), 2),
                'speaking_speed': round(n_words / talking, 3) if talking >= 0.5 else None,
                'pitch_variation': round(float(np.std(12 * np.log2(np.array(pitches) / mean_hz))), 3) if len(pitches) >= 5 else None,
                'confidence': None,
            })
        t += window

    def avg(key, who):
        vals = [p[key] for p in points if p[key] is not None and p['speaker_id'] == who]
        return round(float(np.mean(vals)), 3) if vals else None

    return {
        'units': {'loudness': 'dBFS', 'speaking_speed': 'words/second',
                  'pitch_variation': 'semitones (std, relative to episode mean pitch)'},
        'speaker_averages': {who: {k: avg(k, who) for k in ('loudness', 'speaking_speed', 'pitch_variation')}
                             for who in sorted({p['speaker_id'] for p in points})},
        'points': points,
    }


def music_only(events, speech, min_seconds=0.4):
    """Stage 1 reports music-only stretches: take the talking out of each music event."""
    speech = union([(a, b) for a, b in speech if b - a >= 0.3])
    out = []
    for e in events:
        if e['type'] != 'music':
            out.append(e)
            continue
        start = e['start']
        for a, b in [*overlap(speech, e['start'], e['end']), (e['end'], e['end'])]:
            if a - start >= min_seconds:
                out.append(dict(e, start=round(start, 3), end=round(a, 3)))
            start = b
    return sorted(out, key=lambda e: e['start'])


def version(package):
    """'numpy 2.4.6', or just the name when it is not installed."""
    try:
        return f'{package} {metadata.version(package)}'
    except metadata.PackageNotFoundError:
        return package


def build_episode(episode_id, whisper_result, audio, out_dir, *, source=None,
                  pitch_frames=None, whisper_model='unknown', chunk_edges=(),
                  speaker_turns=None, sound_events=None, tools=None):
    """Write the five Stage 1 files and return their folder.

    speaker_turns: real turns from speakers.py, or None for the one-speaker placeholder.
    sound_events: laughter/music events from sound_events.py, or None if not run.
    """
    duration = round(len(audio) / SAMPLE_RATE, 3)
    sentences = build_sentences(whisper_result)
    if speaker_turns:
        turns = [dict(t, turn_id=f'T{i:04d}') for i, t in enumerate(sorted(speaker_turns, key=lambda t: t['start']), 1)]
        assign_speakers(sentences, turns)
    else:
        turns = speech_turns(sentences)
    events = silence_events(audio) + music_only(sound_events or [], [(t['start'], t['end']) for t in turns])
    events.sort(key=lambda e: e['start'])
    for i, e in enumerate(events, 1):
        e['event_id'] = f'E{i:04d}'
    voice = voice_points(audio, sentences, pitch_frames, turns=turns)

    not_implemented = []
    if not speaker_turns:
        not_implemented.append('speaker_labeling (single-speaker placeholder)')
    if sound_events is None:
        not_implemented += ['laughter_detection', 'music_detection']
    if not pitch_frames:
        not_implemented.append('pitch_variation')
    used = {
        'transcription': f'openai-whisper ({whisper_model})',
        'sentences': 'clix stage1 punctuation/segment grouping',
        'speakers': 'pyannote speaker-diarization-community-1 (' + version('pyannote.audio') + ')' if speaker_turns else 'none: single-speaker placeholder',
        'voice': f"{version('numpy')} RMS + word timestamps + clix pitch.py ({version('librosa')} pYIN)",
        'events': 'numpy RMS silence detector (-45 dBFS, >= 0.5 s)' + (f" + PANNs Cnn14_DecisionLevelMax ({version('panns-inference')})" if sound_events is not None else ''),
    }
    used.update(tools or {})
    episode = {
        'episode_id': episode_id,
        'duration': duration,
        'source': source,
        'created_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'tools': used,
        'chunk_edges': [round(float(c), 3) for c in chunk_edges],
        'not_implemented': not_implemented,
        'transcript_language': whisper_result.get('language'),
    }

    stage1 = Path(out_dir) / episode_id / 'stage1'
    stage1.mkdir(parents=True, exist_ok=True)
    files = {
        'episode.json': episode,
        'transcript.json': sentences,
        'speakers.json': turns,
        'voice.json': voice,
        'events.json': events,
    }
    for name, data in files.items():
        (stage1 / name).write_text(json.dumps(data, ensure_ascii=False, indent=1, allow_nan=False),
                                   encoding='utf-8')
    return stage1


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--episode-id', required=True)
    parser.add_argument('--whisper-json', required=True, help='Whisper result saved with word_timestamps=True')
    parser.add_argument('--media', required=True, help='The audio or video file')
    parser.add_argument('--pitch-json', help='Optional saved output of app.preprocessing.pitch')
    parser.add_argument('--whisper-model', default='unknown')
    parser.add_argument('--out', default='episodes')
    args = parser.parse_args()

    whisper_result = json.loads(Path(args.whisper_json).read_text(encoding='utf-8'))
    audio = decode_audio(args.media)
    pitch_frames = None
    if args.pitch_json:
        pitch_frames = json.loads(Path(args.pitch_json).read_text(encoding='utf-8')).get('frames')
    stage1 = build_episode(args.episode_id, whisper_result, audio, args.out,
                           source=Path(args.media).name, pitch_frames=pitch_frames,
                           whisper_model=args.whisper_model)
    print(f'Stage 1 written to {stage1}')


if __name__ == '__main__':
    main()
