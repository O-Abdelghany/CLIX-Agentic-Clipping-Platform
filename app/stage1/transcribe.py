"""Stage 1 transcription: Whisper large-v3 on Groq's free tier, with a local fallback.

Long audio is cut into chunks (Groq's free tier takes 25 MB per file). Each cut
is moved to the nearest silence so no sentence is split, and the cut times are
returned as `chunk_edges` for the Stage 1 checks. Every chunk's answer is
cached on disk, so a re-run does not spend the free quota again.

Output has the same shape as openai-whisper's result, so build.py reads both:
    {'language': 'ar', 'segments': [{'start', 'end', 'text', 'confidence',
                                     'words': [{'word', 'start', 'end', 'probability'}]}]}
Groq gives no confidence per word, so word `probability` is None (never invented).
Segment confidence = exp(avg_logprob), Whisper's own average token probability.
"""
import json
import math
import time
from pathlib import Path

from app.stage0.ingest import run_ffmpeg, AUDIO_ARGS

GROQ_URL = 'https://api.groq.com/openai/v1/audio/transcriptions'
MAX_BYTES = 24 * 1024 * 1024   # stay under Groq's 25 MB free-tier limit

# A short mixed Egyptian Arabic + English example. Whisper copies the style of
# its prompt, so English words are more likely to stay in Latin letters.
MIXED_PROMPT = ('وبعدين الـ startup دي قفلت بعد 3 شهور، والـ feedback من الـ users كان مهم جدًا. '
                'So we changed the product.')


# ---------- Chunking ----------
def plan_chunks(duration, silences=(), chunk_seconds=600, search=None, loudness=None):
    """Return [(start, end), ...] covering 0..duration. Each cut is moved to the middle
    of the longest silence within `search` seconds of the target, when there is one, else to the
    quietest 0.3 s there (`loudness` = frame_db(audio)) so that a cut does not land inside a word."""
    if search is None:
        search = min(30.0, chunk_seconds / 4)
    cuts, t = [], chunk_seconds
    while t < duration - search:
        near = [s for s in silences if s['end'] > t - search and s['start'] < t + search]
        if near:
            best = max(near, key=lambda s: s['end'] - s['start'])
            cut = (max(best['start'], t - search) + min(best['end'], t + search)) / 2
        elif loudness is not None:
            db, step = loudness
            n = max(1, round(0.3 / step))
            first = int((t - search) / step)
            near_db = db[first:int((t + search) / step)]
            level = [float(near_db[i:i + n].mean()) for i in range(len(near_db) - n + 1)]
            cut = (first + level.index(min(level)) + n / 2) * step
        else:
            cut = t
        cuts.append(round(cut, 3))
        t = cut + chunk_seconds
    bounds = [0.0, *cuts, round(duration, 3)]
    return list(zip(bounds[:-1], bounds[1:]))


def cut_chunk(audio_path, start, end, dst):
    run_ffmpeg(['-ss', f'{start:.3f}', '-t', f'{end - start:.3f}', '-i', str(audio_path), *AUDIO_ARGS, str(dst)])


# ---------- Groq ----------
def call_groq(path, *, api_key, model='whisper-large-v3', language=None, prompt=None,
              post=None, sleep=time.sleep, max_retries=5):
    """One transcription request. Waits and retries when Groq says the rate limit was hit."""
    if post is None:
        import requests
        post = requests.post
    if Path(path).stat().st_size > MAX_BYTES:
        raise ValueError(f'{path} is over 24 MB; use shorter chunks.')
    data = [('model', model), ('response_format', 'verbose_json'), ('temperature', '0'),
            ('timestamp_granularities[]', 'word'), ('timestamp_granularities[]', 'segment')]
    if language:
        data.append(('language', language))
    if prompt:
        data.append(('prompt', prompt))
    for attempt in range(max_retries):
        with open(path, 'rb') as fh:
            resp = post(GROQ_URL, headers={'Authorization': f'Bearer {api_key}'},
                        data=data, files={'file': (Path(path).name, fh, 'audio/mpeg')}, timeout=300)
        if resp.status_code == 200:
            return resp.json()
        if resp.status_code == 429 or resp.status_code >= 500:
            wait = float(resp.headers.get('retry-after') or 20 * (attempt + 1))
            print(f'Groq said {resp.status_code}; waiting {wait:.0f} s before retrying (free-tier limit).')
            sleep(wait)
            continue
        raise RuntimeError(f'Groq error {resp.status_code}: {resp.text[:400]}')
    raise RuntimeError('Groq kept refusing after several retries. Try again later or use --local-whisper.')


REPEAT_JUMP = 0.6   # normal overlaps step back up to 0.42 s in our test files; real repeats went back 1.0 s or more


def drop_repeats(words):
    """Groq works in its own windows and sometimes transcribes the audio where two meet twice: the
    word times jump back. Keep the later version of that audio (the earlier one is a window's cut-off
    end). Returns (words, times where it jumped back)."""
    out, repeats = [], []
    for w in words:
        start = float(w['start'])
        if out and float(out[-1]['start']) - start >= REPEAT_JUMP:
            while out and float(out[-1]['end']) > start + 0.3:
                out.pop()
            repeats.append(start)
        out.append(w)
    return out, repeats


def normalize_groq(resp):
    """Groq returns words and segments as two lists; nest each word in the segment holding its midpoint.

    The words list is already in spoken order. Word times can overlap a little (the next word may
    start before the last one ends), so sorting by time would swap words. Keep Groq's order."""
    words, repeats = drop_repeats(resp.get('words') or [])
    segments = []
    for s in resp.get('segments') or []:
        lp = s.get('avg_logprob')
        segments.append({'start': float(s['start']), 'end': float(s['end']), 'text': s.get('text', '').strip(),
                         'confidence': round(math.exp(lp), 4) if lp is not None else None, 'words': []})
    segments.sort(key=lambda s: s['start'])
    at, last_start = 0, 0.0      # current segment and last word start: both only move forward
    for w in words:
        start = max(float(w['start']), last_start)
        word = {'word': w['word'], 'start': start, 'end': max(float(w['end']), start), 'probability': None}
        last_start = start
        if not segments:
            segments.append({'start': word['start'], 'end': word['end'], 'text': '', 'confidence': None, 'words': []})
        mid = (word['start'] + word['end']) / 2
        # The last segment that started before the word's middle, never one we already left.
        while at + 1 < len(segments) and segments[at + 1]['start'] <= mid:
            at += 1
        segments[at]['words'].append(word)
    return {'language': resp.get('language'), 'segments': [s for s in segments if s['words']], 'repeats': repeats}


def shift(result, offset):
    result['repeats'] = [t + offset for t in result.get('repeats', [])]
    for s in result['segments']:
        s['start'] += offset; s['end'] += offset
        for w in s['words']:
            w['start'] += offset; w['end'] += offset
    return result


def merge(results):
    """Join chunk results that are already shifted to episode time."""
    langs = [r.get('language') for r in results if r.get('language')]
    return {'language': max(set(langs), key=langs.count) if langs else None,
            'segments': [s for r in results for s in r['segments']]}


def transcribe_groq(audio_path, *, duration, api_key, cache_dir, silences=(), language=None,
                    prompt=None, model='whisper-large-v3', chunk_seconds=600, call=call_groq, loudness=None):
    """Transcribe the whole episode. Returns (result, chunk_edges)."""
    cache_dir = Path(cache_dir); cache_dir.mkdir(parents=True, exist_ok=True)
    chunks = plan_chunks(duration, silences, chunk_seconds, loudness=loudness)
    settings = {'model': model, 'language': language, 'prompt': prompt}
    parts = []
    for i, (start, end) in enumerate(chunks):
        cached = cache_dir / f'chunk_{i:03d}.json'
        if cached.exists():
            saved = json.loads(cached.read_text(encoding='utf-8'))
            if saved.get('settings') == settings and saved.get('window') == [start, end]:
                parts.append(shift(normalize_groq(saved['response']), start)); continue
        piece = cache_dir / f'chunk_{i:03d}.mp3'
        cut_chunk(audio_path, start, end, piece)
        print(f'Transcribing chunk {i + 1}/{len(chunks)} ({start:.0f}-{end:.0f} s) with Groq {model}...')
        resp = call(piece, api_key=api_key, model=model, language=language, prompt=prompt)
        cached.write_text(json.dumps({'settings': settings, 'window': [start, end], 'response': resp},
                                     ensure_ascii=False), encoding='utf-8')
        piece.unlink(missing_ok=True)
        parts.append(shift(normalize_groq(resp), start))
    edges = sorted([c[0] for c in chunks[1:]] + [t for p in parts for t in p['repeats']])
    return clamp(merge(parts), duration), edges


def clamp(result, duration):
    """Whisper sometimes stamps the last words a little past the end of the audio."""
    for s in result['segments']:
        for w in s['words']:
            w['start'] = min(max(w['start'], 0.0), duration)
            w['end'] = min(max(w['end'], w['start']), duration)
        s['start'] = min(max(s['start'], 0.0), duration)
        s['end'] = min(max(s['end'], s['start']), duration)
    return result


def transcribe_local(audio_path, *, language=None, prompt=None, model_size='large-v3'):
    """Fallback on your own computer with faster-whisper (free). Runs on the GPU
    (float16) when there is one; if the GPU fails, runs again on the CPU (int8)."""
    try:
        from faster_whisper import WhisperModel
    except ImportError as err:
        raise RuntimeError('pip install faster-whisper to use the local fallback') from err
    from app.stage1.gpu import add_cuda_dlls, free_gpu
    add_cuda_dlls()
    try:
        import ctranslate2
        gpu = ctranslate2.get_cuda_device_count() > 0
    except Exception:
        gpu = False
    runs = [('cuda', 'float16'), ('cpu', 'int8')] if gpu else [('cpu', 'int8')]
    for device, compute_type in runs:
        model = segs = None
        try:
            model = WhisperModel(model_size, device=device, compute_type=compute_type)
            segs, info = model.transcribe(str(audio_path), language=language, initial_prompt=prompt,
                                          word_timestamps=True, vad_filter=True)
            # The real work happens while reading `segs`, so GPU errors show up here.
            segments = [{'start': s.start, 'end': s.end, 'text': s.text.strip(),
                         'confidence': round(math.exp(s.avg_logprob), 4),
                         'words': [{'word': w.word, 'start': w.start, 'end': w.end, 'probability': w.probability}
                                   for w in s.words]}
                        for s in segs]
            break
        except Exception as err:
            if device == 'cpu':
                raise
            print(f'faster-whisper could not use the GPU ({err}); using the CPU.')
        finally:
            del model, segs
            free_gpu()
    return {'language': info.language, 'segments': [s for s in segments if s['words']]}, []
