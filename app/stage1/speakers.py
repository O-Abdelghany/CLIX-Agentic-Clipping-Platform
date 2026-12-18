"""Stage 1 speaker labeling with pyannote's free community-1 pipeline (CC-BY-4.0).

One-time setup:
  1. pip install pyannote.audio
  2. Accept the conditions on https://huggingface.co/pyannote/speaker-diarization-community-1
  3. Create a free token at https://hf.co/settings/tokens and put HF_TOKEN=... in .env

Runs on your own computer. On a CPU it is slow for long episodes, so the result
is cached in stage1/raw/speakers.json and reused.

Cloud option (diarize_cloud): pyannoteAI precision-2, the hosted model from the pyannote company.
Faster (about 80 s for a 2 h podcast, upload included) but PAID after the free trial.
Put PYANNOTEAI_API_KEY=... in .env to use it; Stage 1 falls back to the local model without it.
Tested on ABtalks 272: with the number of speakers given it found exactly the 2 real people;
without it, both tools added tiny extra "speakers" (laughs, overlaps), so pass it when known.
"""
import json
import time
from pathlib import Path

PYANNOTEAI = 'https://api.pyannote.ai/v1'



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


def diarize(audio_path, *, hf_token, cache=None, num_speakers=None, audio=None):
    """audio: optional 16 kHz mono float32 array already decoded (saves decoding the file again)."""
    if cache and Path(cache).exists():
        return json.loads(Path(cache).read_text(encoding='utf-8'))
    try:
        from pyannote.audio import Pipeline
    except ImportError as err:
        raise RuntimeError('pip install pyannote.audio to label speakers') from err
    pipeline = Pipeline.from_pretrained('pyannote/speaker-diarization-community-1', token=hf_token)
    import torch
    # Hand pyannote the audio already in memory (16 kHz mono). Its own file decoder needs
    # extra FFmpeg libraries that are often missing on Windows.
    sr = 16000
    if audio is None:
        import librosa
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


def diarize_cloud(audio_path, *, api_key, cache=None, num_speakers=None, model='precision-2', timeout=1800):
    """Same output as diarize(), from pyannoteAI. Docs: https://docs.pyannote.ai/tutorials/how-to-upload-files"""
    if cache and Path(cache).exists():
        return json.loads(Path(cache).read_text(encoding='utf-8'))
    import requests
    auth = {'Authorization': f'Bearer {api_key}'}
    media = f'media://clix-{Path(audio_path).parent.parent.name}-{int(time.time())}'
    r = requests.post(f'{PYANNOTEAI}/media/input', json={'url': media}, headers=auth, timeout=60)
    r.raise_for_status()
    with open(audio_path, 'rb') as f:        # 1. upload the audio to their temporary storage
        requests.put(r.json()['url'], data=f, headers={'Content-Type': 'application/octet-stream'},
                     timeout=timeout).raise_for_status()
    body = {'url': media, 'model': model}
    if num_speakers:
        body['numSpeakers'] = num_speakers
    r = requests.post(f'{PYANNOTEAI}/diarize', json=body, headers=auth, timeout=60)   # 2. start the job
    r.raise_for_status()
    job, waited = r.json()['jobId'], 0
    while True:                                # 3. wait for it (checks every 2 s)
        time.sleep(2); waited += 2
        r = requests.get(f'{PYANNOTEAI}/jobs/{job}', headers=auth, timeout=60)
        r.raise_for_status()
        data = r.json()
        if data['status'] in ('succeeded', 'failed', 'canceled'):
            break
        if waited > timeout:
            raise RuntimeError(f'pyannoteAI job {job} still {data["status"]} after {timeout} s')
    if data['status'] != 'succeeded':
        raise RuntimeError(f'pyannoteAI job {data["status"]}')
    turns = turns_from_pairs([(s['start'], s['end'], s['speaker']) for s in data['output']['diarization']])
    if cache:
        Path(cache).parent.mkdir(parents=True, exist_ok=True)
        Path(cache).write_text(json.dumps(turns, indent=1), encoding='utf-8')
    return turns
