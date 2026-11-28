"""Stage 1 with every tool on: transcript (mixed Egyptian Arabic + English setting),
pitch, laughter/music (PANNs) and speaker labels (pyannote, only if HF_TOKEN is in .env).
Re-uses the cached Groq answers, so no transcription quota is spent again."""
import json
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.run import load_env, stage1             # noqa: E402
from app.stage1.transcribe import MIXED_PROMPT   # noqa: E402

CASES = {'ar_mixed': (None, MIXED_PROMPT, 2), 'en_richard': ('en', None, 1)}

load_env(str(ROOT / '.env'))
summary = {}
for cid, (lang, prompt, n_speakers) in CASES.items():
    print(f'\n=== {cid} ===', flush=True)
    try:
        folder, rep = stage1(cid, out=str(ROOT / 'episodes'), language=lang, prompt=prompt,
                             speakers=True, events=True, num_speakers=n_speakers)
        ep = json.loads((folder / 'episode.json').read_text(encoding='utf-8'))
        ev = json.loads((folder / 'events.json').read_text(encoding='utf-8'))
        sp = json.loads((folder / 'speakers.json').read_text(encoding='utf-8'))
        summary[cid] = {'checks': rep['summary'], 'not_implemented': ep['not_implemented'], 'tools': ep['tools'],
                        'events': {t: sum(1 for e in ev if e['type'] == t) for t in ('silence', 'laughter', 'music')},
                        'speakers': sorted({t['speaker_id'] for t in sp}), 'turns': len(sp)}
        print(json.dumps(summary[cid], ensure_ascii=False, indent=1), flush=True)
    except Exception:
        summary[cid] = {'error': traceback.format_exc()[-1500:]}
        print(summary[cid]['error'], flush=True)
    (ROOT / 'episodes' / 'stage1_full_summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
print('\nALL DONE', flush=True)
