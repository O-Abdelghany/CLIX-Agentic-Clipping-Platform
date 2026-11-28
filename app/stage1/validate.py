"""Stage 1 checker: the "Code" rows (1-11) of the Stage 1 comparison checklist.

Writes stage1/checks.json. Each check is pass, warn, fail or skipped, with
details. The "Ear" rows (12-17) need a person listening and are listed as
"manual" so the Test Bench can show them.
"""
import argparse
import json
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
TOLERANCE = 0.05  # seconds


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
        elif end < start:
            bad.append(f'{label}: ends ({end}) before it starts ({start})')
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
    gaps = [round(b['start'] - a['start'], 2) for a, b in zip(points, points[1:]) if b['start'] - a['start'] > 1.5]
    speech_seconds = sum((s['end'] - s['start']) for s in data['transcript.json'] if s.get('start') is not None)
    details.append(f'{len(points)} points for about {speech_seconds:.0f} s of speech')
    if gaps and status == 'pass':
        status = 'warn'
        details.append(f'{len(gaps)} gaps longer than 1.5 s between points (fine if nobody was speaking)')
    nulls = sum(1 for p in points if p.get('pitch_variation') is None)
    if points and nulls:
        details.append(f'pitch_variation is null in {nulls} of {len(points)} points')
    results.append(_result(9, 'Voice points come about every second during speech, with units stated', status, details))

    # 10 and 11. Chunk edges
    edges = data['episode.json'].get('chunk_edges') or []
    if not edges:
        results.append(_result(10, 'No sentence is repeated or broken at a chunk edge', 'skipped',
                               ['No chunk edges reported (the tool chunked internally or not at all). The ear check still applies.']))
        results.append(_result(11, 'No event is split at a chunk edge', 'skipped', ['No chunk edges reported.']))
    else:
        bad = []
        sents = data['transcript.json']
        for edge in edges:
            near = [s for s in sents if s.get('start') is not None and abs(s['start'] - edge) < 5 or
                    s.get('end') is not None and abs(s['end'] - edge) < 5]
            texts = [s['text'].strip() for s in near]
            if len(texts) != len(set(texts)):
                bad.append(f'repeated sentence near {edge} s')
        results.append(_result(10, 'No sentence is repeated or broken at a chunk edge', 'fail' if bad else 'pass', bad))
        bad = []
        for edge in edges:
            for a in data['events.json']:
                for b in data['events.json']:
                    if a is not b and a['type'] == b['type'] and abs(a['end'] - edge) < 0.1 and abs(b['start'] - edge) < 0.1:
                        bad.append(f"{a['event_id']} and {b['event_id']} meet at {edge} s")
        results.append(_result(11, 'No event is split at a chunk edge', 'fail' if bad else 'pass', bad))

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
