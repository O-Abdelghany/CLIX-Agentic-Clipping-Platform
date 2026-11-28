"""Pitch measurements relative to a recording's mean voiced pitch.

The baseline belongs to the recording, not an identified speaker. Analyze
single-speaker recordings separately when comparing individual delivery.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess

import librosa
import numpy as np


def analyze_pitch(audio, sample_rate=16000, *, speech_intervals=None,
                  minimum_voiced_probability=0.5, frame_seconds=0.064):
    """Return JSON-safe measurements; silence/unvoiced frames have null pitch.

    Relative change = 100 * (pitch / mean voiced pitch - 1).
    This measures delivery, not engagement or emotion.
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
    hop = max(1, round(sample_rate * 0.02))
    frame_length = 2 ** int(np.ceil(np.log2(sample_rate * frame_seconds)))
    if len(audio) == 0:
        f0, valid, probability = np.array([]), np.array([], dtype=bool), np.array([])
    else:
        f0, voiced, probability = librosa.pyin(
            audio, sr=sample_rate, fmin=65, fmax=500,
            frame_length=frame_length, hop_length=hop,
        )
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
