"""Stage 1 on real data: one English video + three Arabic settings on 5 min of She's Next.

Run from the repo root (run_stage1_test.bat does this). Writes:
    episodes/stage1_test_summary.json   numbers per case, for comparing settings
    episodes/stage1_test_log.txt        everything printed
"""
import glob
import json
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.run import load_env, stage1          # noqa: E402
from app.stage0.ingest import ingest          # noqa: E402
from app.stage1.transcribe import MIXED_PROMPT  # noqa: E402

VIDEOS = ROOT / 'test videos input'
CASES = [
    # id,           file pattern,          start, length, language, prompt
    ('en_richard', 'Secrets of success*', None, None, 'en', None),
    ('ar_lang_ar', "She's Next*",         60,   300,  'ar', None),
    ('ar_auto',    "She's Next*",         60,   300,  None, None),
    ('ar_mixed',   "She's Next*",         60,   300,  None, MIXED_PROMPT),
]


def summarize(folder, report, seconds):
    tr = json.loads((folder / 'transcript.json').read_text(encoding='utf-8'))
    ep = json.loads((folder / 'episode.json').read_text(encoding='utf-8'))
    confs = [s['confidence'] for s in tr if s['confidence'] is not None]
    langs = {}
    for s in tr:
        langs[s['language'] or 'none'] = langs.get(s['language'] or 'none', 0) + 1
    latin_words = sum(1 for s in tr for w in s['words'] if any('a' <= ch.lower() <= 'z' for ch in w['text']))
    return {'seconds_taken': round(seconds, 1), 'tool': ep['tools']['transcription'],
            'sentences': len(tr), 'mean_confidence': round(sum(confs) / len(confs), 3) if confs else None,
            'language_tags': langs, 'words_in_latin_letters': latin_words,
            'checks': report['summary'], 'not_implemented': ep['not_implemented'],
            'first_sentences': [s['text'] for s in tr[:12]]}


def main():
    load_env(str(ROOT / '.env'))
    out = ROOT / 'episodes'
    results = {}
    for cid, pattern, start, length, language, prompt in CASES:
        print(f'\n=== {cid} ===', flush=True)
        matches = glob.glob(str(VIDEOS / pattern))
        if not matches:
            results[cid] = {'error': f'no video matching {pattern}'}; continue
        t0 = time.time()
        try:
            ingest(cid, file=matches[0], out=str(out), start=start, length=length)
            folder, report = stage1(cid, out=str(out), language=language, prompt=prompt,
                                    speakers=False, events=False)
            results[cid] = summarize(folder, report, time.time() - t0)
            print(json.dumps(results[cid], ensure_ascii=False, indent=1), flush=True)
        except Exception as err:
            results[cid] = {'error': f'{type(err).__name__}: {err}', 'trace': traceback.format_exc()[-1500:]}
            print(results[cid]['trace'], flush=True)
        (out / 'stage1_test_summary.json').write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding='utf-8')
    print('\nALL DONE', flush=True)


if __name__ == '__main__':
    main()
