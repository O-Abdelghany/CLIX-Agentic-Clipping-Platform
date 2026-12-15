"""Stage 1 speaker labeling with pyannote's free community-1 pipeline (CC-BY-4.0).

One-time setup:
  1. pip install pyannote.audio
  2. Accept the conditions on https://huggingface.co/pyannote/speaker-diarization-community-1
  3. Create a free token at https://hf.co/settings/tokens and put HF_TOKEN=... in .env

Runs on your own computer. On a CPU it is slow for long episodes, so the result
is cached in stage1/raw/speakers.json and reused.
"""
import json
from pathlib import Path



def turns_from_pairs(pairs):
    """[(start, end, label), ...] -> Stage 1 turns. Labels become SPK1, SPK2... in order of first speech.
    Overlapping speech stays as separate turns whose times cross (Stage 1 doc rule)."""
    names, turns = {}, []
    for start, end, label in sorted(pairs, key=lambda p: p[0]):
        if end <= start:
            continue
        names.setdefault(label, f'SPK{len(names) + 1}')
        turns.append({'turn_id': None, 'speaker_id': names[label], 'start': round(float(start), 3),
                      'end': round(float(end), 3), 'confidence': None})
    return turns


def diarize(audio_path, *, hf_token, cache=None, num_speakers=None):
    if cache and Path(cache).exists():
        return json.loads(Path(cache).read_text(encoding='utf-8'))
    try:
        from pyannote.audio import Pipeline
    except ImportError as err:
        raise RuntimeError('pip install pyannote.audio to label speakers') from err
    pipeline = Pipeline.from_pretrained('pyannote/speaker-diarization-community-1', token=hf_token)
    # Hand pyannote the audio already in memory (16 kHz mono). Its own file decoder needs
    # extra FFmpeg libraries that are often missing on Windows.
    import librosa
    import torch
    audio, sr = librosa.load(str(audio_path), sr=16000, mono=True)
    kwargs = {'num_speakers': num_speakers} if num_speakers else {}
    data = {'waveform': torch.from_numpy(audio)[None, :], 'sample_rate': sr}
    from app.stage1 import gpu
    output = None
    if gpu.cuda_ok():
        try:
            pipeline.to(torch.device('cuda'))
            output = pipeline(data, **kwargs)
        except Exception as err:
            print(f'pyannote could not use the GPU ({err}); using the CPU.')
            pipeline.to(torch.device('cpu'))
            gpu.free_gpu()
    if output is None:
        output = pipeline(data, **kwargs)
    del pipeline
    gpu.free_gpu()   # free the GPU before the next Stage 1 model loads
    pairs = [(turn.start, turn.end, speaker) for turn, speaker in output.speaker_diarization]
    turns = turns_from_pairs(pairs)
    if cache:
        Path(cache).parent.mkdir(parents=True, exist_ok=True)
        Path(cache).write_text(json.dumps(turns, indent=1), encoding='utf-8')
    return turns
