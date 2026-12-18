"""Pitch measurements relative to a recording's mean voiced pitch.

The baseline belongs to the recording, not an identified speaker. Analyze
single-speaker recordings separately when comparing individual delivery.
"""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import json
import os
from pathlib import Path
import subprocess

import librosa
import numpy as np

PARALLEL_FROM_SECONDS = 120   # shorter audio runs in one piece, exactly as before
CHUNK_SECONDS = 60
MARGIN_SECONDS = 2            # extra audio each side so chunk edges match the one-piece result


def _pyin_piece(args):
    audio, sample_rate, frame_length, hop = args
    return librosa.pyin(audio, sr=sample_rate, fmin=65, fmax=500, frame_length=frame_length, hop_length=hop)


def _pyin_gpu(jobs, batch=16):
    """Same pieces, librosa.pyin on a stack of them, Viterbi on the GPU (gpu_viterbi)."""
    from unittest import mock
    from app.preprocessing import gpu_viterbi
    results = []
    for i in range(0, len(jobs), batch):
        group = jobs[i:i + batch]
        _, sample_rate, frame_length, hop = group[0]
        size = max(len(g[0]) for g in group)
        stack = np.zeros((len(group), size), dtype=np.float32)
        for row, g in enumerate(group):
            stack[row, :len(g[0])] = g[0]
        with mock.patch.object(librosa.sequence, 'viterbi', gpu_viterbi.viterbi):
            pf, pv, pp = librosa.pyin(stack, sr=sample_rate, fmin=65, fmax=500,
                                      frame_length=frame_length, hop_length=hop)
        for row, g in enumerate(group):
            n = 1 + len(g[0]) // hop
            results.append((pf[row, :n], pv[row, :n], pp[row, :n]))
    return results


def _pyin(audio, sample_rate, frame_length, hop):
    """librosa.pyin, split into 1-minute pieces on all CPU cores for long audio.

    pYIN is slow (about 7 min for a 2 h podcast on one core). Each piece gets 2 s of extra
    audio on both sides, and only its own frames are kept, so the stitched result lines up
    frame for frame with a one-piece run.
    """
    if len(audio) < PARALLEL_FROM_SECONDS * sample_rate:
        return _pyin_piece((audio, sample_rate, frame_length, hop))
    total = 1 + len(audio) // hop                     # frames librosa makes (center=True)
    per = (CHUNK_SECONDS * sample_rate) // hop        # frames per piece
    margin = (MARGIN_SECONDS * sample_rate) // hop
    jobs, keep = [], []
    for first in range(0, total, per):
        last = min(total, first + per)
        lo = max(0, first - margin)
        hi = min(total, last + margin)
        jobs.append((audio[lo * hop:(hi - 1) * hop + 1], sample_rate, frame_length, hop))
        keep.append((first - lo, last - lo))
    f0 = np.full(total, np.nan)
    voiced = np.zeros(total, dtype=bool)
    probability = np.zeros(total)
    from app.preprocessing import gpu_viterbi
    if gpu_viterbi.available():
        results = _pyin_gpu(jobs)
    else:
        workers = max(1, min(len(jobs), (os.cpu_count() or 2) - 1))
        with ProcessPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(_pyin_piece, jobs))
    for (first, _), (a, b), (pf, pv, pp) in zip(((f, None) for f in range(0, total, per)), keep, results):
        n = b - a
        f0[first:first + n] = pf[a:b]
        voiced[first:first + n] = pv[a:b]
        probability[first:first + n] = pp[a:b]
    return f0, voiced, probability


def _sizes(sample_rate, frame_seconds):
    return max(1, round(sample_rate * 0.02)), 2 ** int(np.ceil(np.log2(sample_rate * frame_seconds)))


def pitch_track(audio, sample_rate=16000, frame_seconds=0.064):
    """The slow part (pYIN) on its own. It does not need the transcript, so Stage 1 can run it
    while Groq is still transcribing, then hand the result to analyze_pitch(track=...)."""
    hop, frame_length = _sizes(sample_rate, frame_seconds)
    return _pyin(np.asarray(audio, dtype=np.float32), sample_rate, frame_length, hop)


def analyze_pitch(audio, sample_rate=16000, *, speech_intervals=None,
                  minimum_voiced_probability=0.5, frame_seconds=0.064, track=None):
    """Return JSON-safe measurements; silence/unvoiced frames have null pitch.

    Relative change = 100 * (pitch / mean voiced pitch - 1).
    This measures delivery, not engagement or emotion.
    track: optional result of pitch_track() for the same audio and settings (skips pYIN).
    """
    audio = np.asarray(audio, dtype=np.float32)
    if audio.ndim != 1 or not np.all(np.isfinite(audio)):
        raise ValueError('Audio must be a finite, mono sample array.')
    if sample_rate < 2000:
        raise ValueError('Sample rate must be at least 2000 Hz.')
    if not np.isfinite(minimum_voiced_probability) or not 0 <= minimum_voiced_probability <= 1:
        raise ValueError('minimum_voiced_probability must be between 0 and 1.')
    if not np.isfinite(frame_seconds) or not 0.032 <= frame_seconds <= 0.256:
        raise ValueError('frame_seconds must be between 0.032 and 0.256.')
    if speech_intervals is not None:
        speech_intervals = list(speech_intervals)
        for start, end in speech_intervals:
            if not (np.isfinite(start) and np.isfinite(end) and 0 <= start <= end):
                raise ValueError('Speech intervals must have finite, ordered, nonnegative boundaries.')
    hop, frame_length = _sizes(sample_rate, frame_seconds)
    if len(audio) == 0:
        f0, valid, probability = np.array([]), np.array([], dtype=bool), np.array([])
    else:
        f0, voiced, probability = track if track is not None else _pyin(audio, sample_rate, frame_length, hop)
        rms = librosa.feature.rms(y=audio, frame_length=frame_length, hop_length=hop)[0]
        valid = voiced & np.isfinite(f0) & (probability >= minimum_voiced_probability) & (rms >= 0.001)
    times = np.arange(len(f0)) * hop / sample_rate
    speech_mask = np.ones(len(f0), dtype=bool)
    if speech_intervals is not None:
        speech_mask[:] = False
        for start, end in speech_intervals:
            speech_mask |= (times >= start) & (times < end)
        valid &= speech_mask
    frames = []
    for i in range(len(f0)):
        time = i * hop / sample_rate
        if time >= len(audio) / sample_rate:
            break
        reasons = []
        if not np.isfinite(f0[i]):
            reasons.append('no_pitch_estimate')
        if not voiced[i]:
            reasons.append('detector_unvoiced')
        if probability[i] < minimum_voiced_probability:
            reasons.append('low_voiced_probability')
        if rms[i] < 0.001:
            reasons.append('too_quiet')
        if speech_intervals is not None and not speech_mask[i]:
            reasons.append('outside_speech_interval')
        frames.append({
            'time_seconds': round(time, 4),
            'raw_pitch_hz': float(f0[i]) if np.isfinite(f0[i]) else None,
            'pitch_hz': float(f0[i]) if valid[i] else None,
            'accepted': bool(valid[i]),
            'rejection_reasons': reasons,
            'detector_voiced': bool(voiced[i]),
            'rms': float(rms[i]),
            'relative_change_percent': None,
            'voiced_probability': float(probability[i]),
            'in_speech_interval': bool(speech_mask[i]) if speech_intervals is not None else None,
        })
    # Summarize exactly the frames returned (exclude the padded end frame).
    pitches = [frame['pitch_hz'] for frame in frames if frame['pitch_hz'] is not None]
    mean = float(np.mean(pitches)) if pitches else None
    for frame in frames:
        if frame['pitch_hz'] is not None:
            frame['relative_change_percent'] = 100 * (frame['pitch_hz'] / mean - 1)
    coverage = len(pitches) / len(frames) if frames else 0.0
    speech_frames = sum(f['in_speech_interval'] is True for f in frames)
    speech_coverage = len(pitches) / speech_frames if speech_frames else None
    quality_coverage = speech_coverage if speech_intervals is not None else coverage
    # This is a coverage heuristic, not a calibrated accuracy estimate.
    quality_status = 'no_pitch' if not pitches else ('limited_coverage' if quality_coverage < 0.2 else 'sufficient_coverage')
    return {
        'duration_seconds': len(audio) / sample_rate,
        'mean_pitch_hz': mean,
        'variation_percent': float(100 * np.std(pitches) / mean) if pitches else None,
        'voiced_fraction': coverage,
        'speech_pitch_coverage': speech_coverage,
        'speech_frame_count': speech_frames if speech_intervals is not None else None,
        'coverage_basis': 'provided_speech_intervals' if speech_intervals is not None else 'whole_recording',
        'quality_status': quality_status,
        'accepted_frame_count': len(pitches),
        'raw_pitch_frame_count': sum(f['raw_pitch_hz'] is not None for f in frames),
        'rejected_frame_count': len(frames) - len(pitches),
        'rejection_reason_counts': dict(Counter(reason for f in frames for reason in f['rejection_reasons'])),
        'total_frame_count': len(frames),
        'settings': {'minimum_pitch_hz': 65, 'maximum_pitch_hz': 500,
                     'minimum_voiced_probability': minimum_voiced_probability,
                     'frame_length_samples': frame_length, 'minimum_rms': 0.001},
        'baseline': 'recording_mean_voiced_pitch',
        'frames': frames,
    }


def analyze_file(path, *, max_seconds=None, speech_intervals=None):
    """Decode an audio/video file using FFmpeg and analyze its mono audio."""
    if not Path(path).is_file():
        raise FileNotFoundError(path)
    if max_seconds is not None and (not np.isfinite(max_seconds) or max_seconds <= 0):
        raise ValueError('max_seconds must be positive and finite.')
    command = ['ffmpeg', '-v', 'error', '-i', str(path)]
    if max_seconds is not None:
        command += ['-t', str(max_seconds)]
    command += ['-vn', '-ac', '1', '-ar', '16000', '-f', 'f32le', 'pipe:1']
    result = subprocess.run(command, capture_output=True)
    if result.returncode:
        raise RuntimeError('Audio decoding failed: ' + result.stderr.decode(errors='replace'))
    return analyze_pitch(np.frombuffer(result.stdout, dtype='<f4').copy(), speech_intervals=speech_intervals)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input')
    parser.add_argument('--output', required=True)
    parser.add_argument('--max-seconds', type=float)
    args = parser.parse_args()
    result = analyze_file(args.input, max_seconds=args.max_seconds)
    Path(args.output).write_text(json.dumps(result, indent=2, allow_nan=False), encoding='utf-8')
    print(json.dumps({k: v for k, v in result.items() if k != 'frames'}, indent=2))


if __name__ == '__main__':
    main()
