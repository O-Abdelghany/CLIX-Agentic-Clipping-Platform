"""Stage 1 checker: the "Code" rows (1-11 and 18) of the Stage 1 comparison checklist.

Writes stage1/checks.json. Each check is pass, warn, fail or skipped, with
details. The "Ear" rows (12-17) need a person listening and are listed as
"manual" so the Test Bench can show them.
"""
import argparse
import json
import re
from pathlib import Path

FILES = ['episode.json', 'transcript.json', 'speakers.json', 'voice.json', 'events.json']
REQUIRED = {
    'transcript': ['sentence_id', 'speaker_id', 'start', 'end', 'text', 'language', 'confidence', 'words'],
    'word': ['text', 'start', 'end', 'confidence'],
    'speakers': ['turn_id', 'speaker_id', 'start', 'end', 'confidence'],
    'voice_point': ['speaker_id', 'start', 'end', 'loudness', 'speaking_speed', 'pitch_variation', 'confidence'],
    'events': ['event_id', 'type', 'start', 'end', 'confidence', 'speaker_id'],
}
MANUAL = [
    (12, 'One person keeps one ID at the start, middle and end'),
    (13, 'Text and times match the audio'),
    (14, 'Language tags are correct, including mixed speech'),
    (15, 'Laughter is detected and given to the right person'),
    (16, 'Silence and music events are real'),
    (17, 'Overlapping speech shows the right speakers and times'),
]
SENTENCE_END = re.compile(r'[.!?؟…]["\')\]]*$')
TOLERANCE = 0.05  # seconds
# Check 18: first guesses, tuned on one real clip. Change them when there is more labelled audio.
TRANSLATION_MIN_SECONDS = 10
TRANSLATION_MAX_CONFIDENCE = 0.7


def _result(number, name, status, details=None):
    return {'number': number, 'check': name, 'method': 'code', 'status': status,
            'details': details or []}


def _timed_items(data):
    """Yield (label, item) for every item that has start/end."""
    for s in data['transcript.json']:
        yield f"sentence {s.get('sentence_id')}", s
        for j, w in enumerate(s.get('words', [])):
            yield f"word {j} of {s.get('sentence_id')}", w
    for t in data['speakers.json']:
        yield f"turn {t.get('turn_id')}", t
    for p in data['voice.json'].get('points', []):
        yield f"voice point at {p.get('start')}", p
    for e in data['events.json']:
        yield f"event {e.get('event_id')}", e


def translation_suspects(sentences):
    """Long runs of unsure, all-English sentences in a mostly Arabic/mixed episode.

    Whisper sometimes translates Arabic speech into English. This cannot prove it; it says where to listen.
    """
    tagged = [s for s in sentences if s.get('language')]
    if sum(s['language'] != 'en' for s in tagged) * 2 < len(tagged):
        return []
    runs, run = [], []
    for s in [*sentences, {}]:
        c = s.get('confidence')
        if s.get('language') == 'en' and s.get('start') is not None and c is not None and c < TRANSLATION_MAX_CONFIDENCE:
            run.append(s)
        else:
            if run and run[-1]['end'] - run[0]['start'] >= TRANSLATION_MIN_SECONDS:
                runs.append(run)
            run = []
    return [f"{r[0]['sentence_id']}-{r[-1]['sentence_id']} ({r[0]['start']:.1f}-{r[-1]['end']:.1f} s): "
            'all English with low confidence. Listen: was this Arabic?' for r in runs]


def validate(stage1_dir):
    stage1 = Path(stage1_dir)
    results, data = [], {}

    # 1. Files exist and are valid JSON
    problems = []
    for name in FILES:
        path = stage1 / name
        if not path.exists():
            problems.append(f'{name} is missing')
            continue
        try:
            data[name] = json.loads(path.read_text(encoding='utf-8'))
        except json.JSONDecodeError as err:
            problems.append(f'{name} is not valid JSON: {err}')
    results.append(_result(1, 'All five files exist and open as valid JSON', 'fail' if problems else 'pass', problems))
    if problems:
        return _finish(stage1, results, stopped=True)

    duration = data['episode.json'].get('duration')

    # 2. Required fields
    missing = []
    def need(label, item, fields):
        for f in fields:
            if f not in item:
                missing.append(f'{label} has no "{f}"')
    for s in data['transcript.json']:
        need(f"sentence {s.get('sentence_id')}", s, REQUIRED['transcript'])
        if s.get('language') not in ('ar', 'en', 'mixed', None):
            missing.append(f"sentence {s.get('sentence_id')}: unknown language {s.get('language')}")
        for j, w in enumerate(s.get('words', [])):
            need(f"word {j} of {s.get('sentence_id')}", w, REQUIRED['word'])
    for t in data['speakers.json']:
        need(f"turn {t.get('turn_id')}", t, REQUIRED['speakers'])
    for p in data['voice.json'].get('points', []):
        need(f"voice point at {p.get('start')}", p, REQUIRED['voice_point'])
    for e in data['events.json']:
        need(f"event {e.get('event_id')}", e, REQUIRED['events'])
    results.append(_result(2, 'Every record has all its required fields', 'fail' if missing else 'pass', missing[:20]))

    # 3. Times inside the episode, end after start
    bad = []
    for label, item in _timed_items(data):
        start, end = item.get('start'), item.get('end')
        if start is None or end is None:
            continue
        if start < -TOLERANCE or (duration is not None and end > duration + TOLERANCE):
            bad.append(f'{label}: {start}-{end} is outside 0-{duration}')
        elif end <= start:
            bad.append(f'{label}: ends ({end}) at or before its start ({start})')
    results.append(_result(3, 'Times are inside the episode, and each end is after its start',
                           'fail' if bad else 'pass', bad[:20]))

    # 4. Unique IDs, sentences in time order
    bad = []
    for name, key in [('transcript.json', 'sentence_id'), ('speakers.json', 'turn_id'), ('events.json', 'event_id')]:
        ids = [x.get(key) for x in data[name]]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            bad.append(f'{name}: repeated {key} {dupes[:5]}')
    starts = [s['start'] for s in data['transcript.json'] if s.get('start') is not None]
    out_of_order = sum(1 for a, b in zip(starts, starts[1:]) if b < a - TOLERANCE)
    if out_of_order:
        bad.append(f'{out_of_order} sentence(s) start before the previous one')
    results.append(_result(4, 'IDs are unique, and sentences are in time order', 'fail' if bad else 'pass', bad))

    # 5. Confidence between 0 and 1 or null
    bad = []
    for label, item in _timed_items(data):
        c = item.get('confidence')
        if c is not None and not (isinstance(c, (int, float)) and 0 <= c <= 1):
            bad.append(f'{label}: confidence {c}')
    results.append(_result(5, 'Confidence is between 0 and 1, or null', 'fail' if bad else 'pass', bad[:20]))

    # 6. Speaker IDs exist in speakers.json
    known = {t.get('speaker_id') for t in data['speakers.json']}
    used = {s.get('speaker_id') for s in data['transcript.json']}
    used |= {p.get('speaker_id') for p in data['voice.json'].get('points', [])}
    used |= {e.get('speaker_id') for e in data['events.json'] if e.get('speaker_id') is not None}
    unknown = sorted(u for u in used - known if u is not None)
    results.append(_result(6, 'Every speaker_id used in other files exists in speakers.json',
                           'fail' if unknown else 'pass', [f'unknown speaker {u}' for u in unknown]))

    # 7. Word times inside sentence times
    bad = []
    for s in data['transcript.json']:
        if s.get('start') is None:
            continue
        for w in s.get('words', []):
            if w.get('start') is None:
                continue
            if w['start'] < s['start'] - TOLERANCE or w['end'] > s['end'] + TOLERANCE:
                bad.append(f"{s['sentence_id']}: word '{w['text']}' {w['start']}-{w['end']} outside {s['start']}-{s['end']}")
    results.append(_result(7, 'Word times fall inside their sentence times', 'fail' if bad else 'pass', bad[:20]))

    # 8. Words without times are counted and reported
    untimed = sum(1 for s in data['transcript.json'] for w in s.get('words', []) if w.get('start') is None)
    total = sum(len(s.get('words', [])) for s in data['transcript.json'])
    results.append(_result(8, 'Words without times are counted and reported',
                           'warn' if untimed else 'pass', [f'{untimed} of {total} words have no times']))

    # 9. Voice points about every second during speech, units stated
    voice = data['voice.json']
    details, status = [], 'pass'
    units = voice.get('units') or {}
    for key in ('loudness', 'speaking_speed', 'pitch_variation'):
        if key not in units:
            details.append(f'no unit for {key}')
            status = 'fail'
    points = voice.get('points', [])
    have = {(p.get('speaker_id'), int(round(p['start']))) for p in points}
    want = set()
    for t in data['speakers.json']:
        for k in range(int(t['start']), int(t['end']) + 1):
            if min(t['end'], k + 1) - max(t['start'], k) >= 0.5:
                want.add((t['speaker_id'], k))
    lost = len(want - have)
    details.append(f'{len(points)} points; {len(want) - lost} of {len(want)} speaker-seconds of speech are covered')
    if lost and status == 'pass':
        status = 'fail' if lost > 0.05 * len(want) else 'warn'
    nulls = sum(1 for p in points if p.get('pitch_variation') is None)
    if points and nulls:
        details.append(f'pitch_variation is null in {nulls} of {len(points)} points')
    results.append(_result(9, 'Voice points come about every second during speech, with units stated', status, details))

    # 10. Chunk edges (the ear check still applies)
    edges = data['episode.json'].get('chunk_edges') or []
    if not edges:
        results.append(_result(10, 'No sentence is repeated or broken at a chunk edge', 'skipped',
                               ['No chunk edges reported (the tool chunked internally or not at all). The ear check still applies.']))
    else:
        bad, unsure = [], []
        sents = [s for s in data['transcript.json'] if s.get('start') is not None]
        for edge in edges:
            before = [s for s in sents if s['end'] <= edge + 0.5 and edge - s['end'] < 5]
            after = [s for s in sents if s['end'] > edge + 0.5 and s['start'] - edge < 5]
            same = {s['text'].strip() for s in before} & {s['text'].strip() for s in after}
            if any(len(text.split()) >= 3 for text in same):       # "Okay." twice is normal speech
                bad.append(f'repeated sentence near {edge} s')
            if any(e['type'] == 'silence' and e['start'] <= edge <= e['end'] for e in data['events.json']):
                continue                                            # cut inside a real silence
            if before and not SENTENCE_END.search(before[-1]['text'].strip()):
                unsure.append(f"{before[-1]['sentence_id']} has no full stop at the {edge} s edge. Listen: is it broken?")
            else:
                unsure.append(f'no silence at the {edge} s edge. Listen: is a sentence broken there?')
        results.append(_result(10, 'No sentence is repeated or broken at a chunk edge',
                               'fail' if bad else 'warn' if unsure else 'pass', bad + unsure))

    # 11. Split events. Two events of one type that touch are one event cut in half, at any edge
    # (the sound detector also works in its own 60 s windows).
    bad = []
    by_type = {}
    for e in sorted(data['events.json'], key=lambda e: e['start']):
        last = by_type.get(e['type'])
        if last and e['start'] - last['end'] < 0.1:
            bad.append(f"{last['event_id']} and {e['event_id']} meet at {e['start']} s")
        by_type[e['type']] = e
    results.append(_result(11, 'No event is split at a chunk edge', 'fail' if bad else 'pass', bad))

    # 18. Possible translation (a warning, never a fail: only listening can tell)
    suspects = translation_suspects(data['transcript.json'])
    results.append(_result(18, 'No long stretch looks translated into English',
                           'warn' if suspects else 'pass', suspects))

    return _finish(stage1, results)


def _finish(stage1, results, stopped=False):
    for number, name in MANUAL:
        results.append({'number': number, 'check': name, 'method': 'ear', 'status': 'manual', 'details': []})
    summary = {s: sum(1 for r in results if r['status'] == s) for s in ('pass', 'warn', 'fail', 'skipped', 'manual')}
    report = {'stage': 1, 'stopped_early': stopped, 'summary': summary, 'checks': results}
    (stage1 / 'checks.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage1_dir')
    report = validate(parser.parse_args().stage1_dir)
    for r in report['checks']:
        print(f"{r['number']:>2} {r['status']:<8} {r['check']}")
    print(report['summary'])


if __name__ == '__main__':
    main()
