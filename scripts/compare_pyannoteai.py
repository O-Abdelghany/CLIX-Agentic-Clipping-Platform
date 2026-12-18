"""Test only: label speakers with pyannoteAI cloud and compare it with our local pyannote result.

    python scripts/compare_pyannoteai.py <episode_id> [--model precision-2|precision-3|community-1]

Needs PYANNOTEAI_API_KEY=... in .env (free trial at https://dashboard.pyannote.ai; after the
trial it is PAID, billed per second of audio). Uploads episodes/<id>/stage0/audio.mp3, times
upload + waiting + download, and compares with episodes/<id>/stage1/raw/speakers.json.
Changes nothing in the pipeline; writes only episodes/<id>/pyannoteai_<model>.json.
API docs: https://docs.pyannote.ai/tutorials/how-to-upload-files , .../how-to-diarize-audio
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import requests
from scipy.optimize import linear_sum_assignment

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.run import load_env  # noqa: E402
from app.stage1.speakers import turns_from_pairs  # noqa: E402

API = 'https://api.pyannote.ai/v1'
STEP = 0.1   # compare who speaks every 0.1 s


def cloud_diarize(audio_path, key, model, name, num_speakers=None):
    auth = {'Authorization': f'Bearer {key}'}
    times = {}
    t0 = time.monotonic()
    media = f'media://clix-{name}'
    r = requests.post(f'{API}/media/input', json={'url': media}, headers=auth, timeout=60)
    r.raise_for_status()
    with open(audio_path, 'rb') as f:
        requests.put(r.json()['url'], data=f, headers={'Content-Type': 'application/octet-stream'},
                     timeout=1800).raise_for_status()
    times['upload'] = time.monotonic() - t0
    t1 = time.monotonic()
    r = requests.post(f'{API}/diarize', json={'url': media, 'model': model, **({'numSpeakers': num_speakers} if num_speakers else {})}, headers=auth, timeout=60)
    r.raise_for_status()
    job = r.json()['jobId']
    print('job', job, 'started; waiting...', flush=True)
    while True:
        time.sleep(2)
        r = requests.get(f'{API}/jobs/{job}', headers=auth, timeout=60)
        r.raise_for_status()
        data = r.json()
        if data['status'] in ('succeeded', 'failed', 'canceled'):
            break
    times['processing'] = time.monotonic() - t1
    times['total'] = time.monotonic() - t0
    if data['status'] != 'succeeded':
        raise SystemExit(f'pyannoteAI job {data["status"]}: {json.dumps(data)[:500]}')
    return data['output']['diarization'], times


def grid(turns, n):
    """Who talks in each 0.1 s step: a set of speaker names (overlaps keep both)."""
    cells = [set() for _ in range(n)]
    for t in turns:
        for i in range(int(t['start'] / STEP), min(n, int(t['end'] / STEP))):
            cells[i].add(t['speaker_id'])
    return cells


def compare(local, cloud):
    n = int(max(t['end'] for t in local + cloud) / STEP) + 1
    a, b = grid(local, n), grid(cloud, n)
    la = sorted({t['speaker_id'] for t in local})
    lb = sorted({t['speaker_id'] for t in cloud})
    # The two tools name people differently (SPK1 vs SPEAKER_00): pair names by most shared time.
    shared = np.zeros((len(la), len(lb)))
    for x, y in zip(a, b):
        for p in x:
            for q in y:
                shared[la.index(p), lb.index(q)] += STEP
    rows, cols = linear_sum_assignment(-shared)
    rename = {lb[c]: la[r] for r, c in zip(rows, cols)}
    talk_any = [i for i in range(n) if a[i] or b[i]]
    same = sum(a[i] == {rename.get(q, q) for q in b[i]} for i in talk_any)
    speech_a = sum(bool(x) for x in a) * STEP
    speech_b = sum(bool(y) for y in b) * STEP
    return {'local_speakers': len(la), 'cloud_speakers': len(lb),
            'pairs (cloud -> local)': rename,
            'same_speakers_percent': round(100 * same / len(talk_any), 2),
            'local_speech_seconds': round(speech_a, 1), 'cloud_speech_seconds': round(speech_b, 1),
            'speaking_time_per_speaker_local': {p: round(sum(p in x for x in a) * STEP, 1) for p in la},
            'speaking_time_per_speaker_cloud': {rename.get(q, q): round(sum(q in y for y in b) * STEP, 1) for q in lb}}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('episode')
    p.add_argument('--model', default='precision-2', choices=['precision-2', 'precision-3', 'community-1'])
    p.add_argument('--speakers', type=int, help='Exact number of speakers, if known')
    args = p.parse_args()
    load_env()
    key = os.environ.get('PYANNOTEAI_API_KEY')
    if not key:
        raise SystemExit('PYANNOTEAI_API_KEY is missing. Add the line PYANNOTEAI_API_KEY=... to the .env file.')
    ep = Path('episodes') / args.episode
    local = json.loads((ep / 'stage1' / 'raw' / 'speakers.json').read_text(encoding='utf-8'))
    raw, times = cloud_diarize(ep / 'stage0' / 'audio.mp3', key, args.model, f'{args.episode}-{int(time.time())}', args.speakers)
    cloud = turns_from_pairs([(s['start'], s['end'], s['speaker']) for s in raw])
    report = {'model': args.model, 'num_speakers': args.speakers, 'seconds': {k: round(v, 1) for k, v in times.items()}, **compare(local, cloud)}
    (ep / f"pyannoteai_{args.model}{'_n' + str(args.speakers) if args.speakers else ''}.json").write_text(json.dumps({'report': report, 'turns': cloud}, indent=1),
                                                      encoding='utf-8')
    print(json.dumps(report, indent=1))


if __name__ == '__main__':
    main()
