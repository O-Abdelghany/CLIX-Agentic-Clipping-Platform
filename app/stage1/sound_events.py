"""Stage 1 laughter and music detection with PANNs (free, trained on AudioSet).

One-time setup: pip install panns-inference torch
The first run downloads the model checkpoint (a few hundred MB) into ~/panns_data.

The detector says what sound is present, not who made it, so `speaker_id` is
null for every event (Stage 1 rule: never guess).
"""
import json
from pathlib import Path

import numpy as np

TARGETS = {'laughter': 'Laughter', 'music': 'Music'}
SR = 32000          # PANNs works at 32 kHz
WINDOW = 60         # seconds per pass, keeps memory low on a laptop


def events_from_probs(probs, fps, kind, *, threshold=0.5, min_seconds=0.4, merge_gap=0.3, offset=0.0):
    """Turn a per-frame probability curve into events: frames above `threshold`,
    joined across gaps shorter than `merge_gap`, kept if at least `min_seconds` long."""
    above = np.asarray(probs) >= threshold
    runs, start = [], None
    for i, on in enumerate(list(above) + [False]):
        if on and start is None:
            start = i
        elif not on and start is not None:
            runs.append([start, i]); start = None
    merged = []
    for r in runs:
        if merged and (r[0] - merged[-1][1]) / fps < merge_gap:
            merged[-1][1] = r[1]
        else:
            merged.append(r)
    events = []
    for a, b in merged:
        if (b - a) / fps >= min_seconds:
            events.append({'event_id': None, 'type': kind, 'start': round(offset + a / fps, 3),
                           'end': round(offset + b / fps, 3), 'speaker_id': None,
                           'confidence': round(float(np.mean(probs[a:b])), 4)})
    return events


def join_across_windows(events, gap=0.3, min_seconds=0.0):
    """An event cut by a window edge comes back as one event (Stage 1 rule)."""
    out = []
    for e in sorted(events, key=lambda e: (e['type'], e['start'])):
        last = next((o for o in reversed(out) if o['type'] == e['type']), None)
        if last and e['start'] - last['end'] <= gap:
            last['end'] = max(last['end'], e['end'])
            last['confidence'] = round((last['confidence'] + e['confidence']) / 2, 4)
        else:
            out.append(dict(e))
    out = [e for e in out if e['end'] - e['start'] >= min_seconds - 1e-6]
    return sorted(out, key=lambda e: e['start'])


PANNS_FILES = {
    'class_labels_indices.csv': 'http://storage.googleapis.com/us_audioset/youtube_corpus/v1/csv/class_labels_indices.csv',
    'Cnn14_DecisionLevelMax.pth': 'https://zenodo.org/record/3987831/files/Cnn14_DecisionLevelMax_mAP%3D0.385.pth?download=1',
}


def ensure_panns_files(folder=None):
    """panns-inference downloads its files with `wget`, which Windows does not have.
    Fetch them with requests first, into the folder it expects (~/panns_data)."""
    import requests
    folder = Path(folder or Path.home() / 'panns_data')
    folder.mkdir(parents=True, exist_ok=True)
    for name, url in PANNS_FILES.items():
        target = folder / name
        if target.exists() and target.stat().st_size > 0:
            continue
        print(f'Downloading {name} (one time)...', flush=True)
        part = target.with_suffix(target.suffix + '.part')
        with requests.get(url, stream=True, timeout=60) as r:
            r.raise_for_status()
            with open(part, 'wb') as f:
                for block in r.iter_content(1 << 20):
                    f.write(block)
        part.replace(target)


def detect(audio_path, *, cache=None, threshold=0.5):
    if cache and Path(cache).exists():
        return json.loads(Path(cache).read_text(encoding='utf-8'))
    ensure_panns_files()
    try:
        import librosa
        from panns_inference import SoundEventDetection, labels
    except ImportError as err:
        raise RuntimeError('pip install panns-inference torch to detect laughter and music') from err
    audio, _ = librosa.load(str(audio_path), sr=SR, mono=True)
    from app.stage1 import gpu
    index = {kind: labels.index(name) for kind, name in TARGETS.items()}
    devices = ['cuda', 'cpu'] if gpu.cuda_ok() else ['cpu']
    for device in devices:
        sed = None
        try:
            sed = SoundEventDetection(checkpoint_path=None, device=device)
            found = []
            for start in range(0, len(audio), WINDOW * SR):
                piece = audio[start:start + WINDOW * SR]
                if len(piece) < SR:
                    break
                frames = sed.inference(piece[None, :])[0]        # (frames, 527)
                fps = frames.shape[0] / (len(piece) / SR)
                for kind, idx in index.items():
                    found += events_from_probs(frames[:, idx], fps, kind, threshold=threshold, min_seconds=0, offset=start / SR)
            break
        except Exception as err:
            if device == 'cpu':
                raise
            print(f'PANNs could not use the GPU ({err}); using the CPU.')
        finally:
            del sed
            gpu.free_gpu()   # free the GPU before the next model loads
    events = join_across_windows(found, min_seconds=0.4)   # drop short blips only after joining
    if cache:
        Path(cache).parent.mkdir(parents=True, exist_ok=True)
        Path(cache).write_text(json.dumps(events, indent=1), encoding='utf-8')
    return events
