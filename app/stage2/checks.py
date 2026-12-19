"""Code checks 3-11 from the Stage 1 comparison checklist.

Each check is a small function that adds problems to the report.
Checks 1-2 (files exist, records have their fields) run while loading, in prep.py.
Levels: checks 3-7 are errors; 8-11 are warnings (except a missing voice unit).
"""

import math
from collections import Counter, defaultdict
from statistics import median

from app.schemas.stage1 import EVENT_TYPES, LANGUAGES
from app.stage2.report import CheckReport
from app.text import normalize

VOICE_UNITS = ("loudness", "speaking_speed", "pitch_variation")
VOICE_STEP_RANGE = (0.5, 2.0)  # seconds; points should come "about every second"
OVERSHOOT_TOLERANCE = 0.5  # seconds; an end this far past the audio's end is trimmed, not an error


def run_checks(data, report: CheckReport) -> None:
    """Run checks 3-11 on loaded Stage 1 data (an app.stage2.prep.Stage1Data)."""
    check_allowed_values(data, report)
    trim_small_overshoots(data, report)
    check_times(data, report)
    check_ids_and_order(data, report)
    check_confidence(data, report)
    check_speakers(data, report)
    check_word_times(data, report)
    check_untimed_words(data, report)
    check_voice(data, report)
    check_sentences_at_edges(data, report)
    check_events_at_edges(data, report)


def check_allowed_values(data, report: CheckReport) -> None:
    """Part of check 2: language and event type use the agreed values."""
    for s in data.sentences:
        if s.language not in LANGUAGES:
            report.add(2, "error", f"language {s.language!r} not in {LANGUAGES}", s.sentence_id)
    for e in data.events:
        if e.type not in EVENT_TYPES:
            report.add(2, "error", f"event type {e.type!r} not in {EVENT_TYPES}", e.event_id)


def _timed_items(data):
    """Yield (item_id, start, end) for everything with times."""
    for s in data.sentences:
        yield s.sentence_id, s.start, s.end
        for i, w in enumerate(s.words):
            if w.start is not None and w.end is not None:
                yield f"{s.sentence_id} word {i + 1}", w.start, w.end
    for t in data.turns:
        yield t.turn_id, t.start, t.end
    for p in data.voice.points:
        yield f"{p.speaker_id}@{p.start}", p.start, p.end
    for e in data.events:
        yield e.event_id, e.start, e.end


def trim_small_overshoots(data, report: CheckReport) -> None:
    """Part of check 3: an end up to OVERSHOOT_TOLERANCE past the episode's end is cut back to
    the end, with a warning. Tools round differently (pyannote ended a turn 0.09 s after the
    audio), and one such slip must not block Stage 2. Only the copy in memory changes; the
    Stage 1 files are never edited. Bigger overshoots stay errors in check_times."""
    duration = data.episode.duration
    if not (math.isfinite(duration) and duration > 0):
        return
    items = [(s.sentence_id, s) for s in data.sentences]
    items += [(s.sentence_id, w) for s in data.sentences for w in s.words if w.end is not None]
    items += [(t.turn_id, t) for t in data.turns]
    items += [(f"{p.speaker_id}@{p.start}", p) for p in data.voice.points]
    items += [(e.event_id, e) for e in data.events]
    trimmed = []
    for item_id, item in items:
        if item.start < duration < item.end <= duration + OVERSHOOT_TOLERANCE:
            trimmed.append(f"{item_id} {item.end}")
            item.end = duration
    if trimmed:
        report.add(3, "warning", f"{len(trimmed)} end time(s) ran up to {OVERSHOOT_TOLERANCE} s past the "
                   f"episode end ({duration}) and were cut back to it: {', '.join(trimmed[:5])}")


def check_times(data, report: CheckReport) -> None:
    """Check 3: times are inside the episode, and each end is after its start."""
    duration = data.episode.duration
    if not (math.isfinite(duration) and duration > 0):
        # One clear error instead of one per item.
        report.add(3, "error", f"episode duration {duration} is not a positive number",
                   "episode.json")
        return
    for s in data.sentences:
        for w in s.words:
            if (w.start is None) != (w.end is None):
                report.add(3, "error", f"word {w.text!r} has only one of start/end",
                           s.sentence_id)
    zero_length = []
    for item_id, start, end in _timed_items(data):
        if 0 <= start == end <= duration:
            # No length (start == end): common for single words from Whisper. The Stage 1
            # team's own check allows it, so this is a warning, collected into one line.
            zero_length.append(item_id)
            continue
        if not (0 <= start < end <= duration):
            # Report word problems under their sentence ID, so they are easy to find.
            report.add(
                3, "error",
                f"bad time range {start}-{end} (episode is 0-{duration})",
                item_id.split(" word ")[0],
            )
    if zero_length:
        report.add(3, "warning", f"{len(zero_length)} item(s) have no length (start == end), "
                   f"e.g. {', '.join(zero_length[:5])}")


def check_ids_and_order(data, report: CheckReport) -> None:
    """Check 4: IDs are unique, and sentences are in time order."""
    for ids in (
        [s.sentence_id for s in data.sentences],
        [t.turn_id for t in data.turns],
        [e.event_id for e in data.events],
    ):
        for item_id, count in Counter(ids).items():
            if count > 1:
                report.add(4, "error", f"ID used {count} times", item_id)
    for prev, cur in zip(data.sentences, data.sentences[1:]):
        if cur.start < prev.start:
            report.add(4, "error", f"starts before the previous sentence {prev.sentence_id}",
                       cur.sentence_id)


def _bad_confidence(c) -> bool:
    return c is not None and (math.isnan(c) or not 0 <= c <= 1)


def check_confidence(data, report: CheckReport) -> None:
    """Check 5: confidence is between 0 and 1, or null."""
    items = []
    for s in data.sentences:
        items.append((s.sentence_id, s.confidence))
        items += [(s.sentence_id, w.confidence) for w in s.words]
    items += [(t.turn_id, t.confidence) for t in data.turns]
    items += [(f"{p.speaker_id}@{p.start}", p.confidence) for p in data.voice.points]
    items += [(e.event_id, e.confidence) for e in data.events]
    for item_id, c in items:
        if _bad_confidence(c):
            report.add(5, "error", f"confidence {c} is not between 0 and 1", item_id)


def check_speakers(data, report: CheckReport) -> None:
    """Check 6: every speaker_id used in other files exists in speakers.json."""
    known = {t.speaker_id for t in data.turns}
    used = [(s.sentence_id, s.speaker_id) for s in data.sentences]
    used += [(e.event_id, e.speaker_id) for e in data.events if e.speaker_id is not None]
    used += [(f"{p.speaker_id}@{p.start}", p.speaker_id) for p in data.voice.points]
    used += [(spk, spk) for spk in data.voice.speaker_averages]
    for item_id, spk in used:
        if spk not in known:
            report.add(6, "error", f"speaker {spk!r} is not in speakers.json", item_id)


def check_word_times(data, report: CheckReport) -> None:
    """Check 7: word times fall inside their sentence times."""
    for s in data.sentences:
        for w in s.words:
            if w.start is None or w.end is None:
                continue
            if w.start < s.start or w.end > s.end:
                report.add(7, "error",
                           f"word {w.text!r} {w.start}-{w.end} is outside the sentence "
                           f"{s.start}-{s.end}", s.sentence_id)


def check_untimed_words(data, report: CheckReport) -> None:
    """Check 8: words without times are counted and reported."""
    where = [s.sentence_id for s in data.sentences for w in s.words
             if w.start is None or w.end is None]
    if where:
        ids = ", ".join(sorted(set(where)))
        report.add(8, "warning", f"{len(where)} word(s) have no times, in: {ids}")


def check_voice(data, report: CheckReport) -> None:
    """Check 9: voice points come about every second during speech, with units stated."""
    missing = [u for u in VOICE_UNITS if not data.voice.units.get(u)]
    if missing:
        report.add(9, "error", f"no unit given for: {', '.join(missing)}", "voice.json")
    starts = defaultdict(list)
    for p in data.voice.points:
        starts[p.speaker_id].append(p.start)
    low, high = VOICE_STEP_RANGE
    for spk, times in sorted(starts.items()):
        times.sort()
        steps = [b - a for a, b in zip(times, times[1:])]
        if steps and not low <= median(steps) <= high:
            report.add(9, "warning",
                       f"voice points are {median(steps):.2f} s apart (expected about 1 s)", spk)


EDGE_TOLERANCE = 0.3  # seconds; how close to a chunk edge counts as "at the edge"


def _pairs_at_edges(items, edges):
    """Yield (edge, a, b) for consecutive items whose gap contains a chunk edge (± tolerance)."""
    for a, b in zip(items, items[1:]):
        for edge in edges:
            if a.end - EDGE_TOLERANCE <= edge <= b.start + EDGE_TOLERANCE:
                yield edge, a, b


def check_sentences_at_edges(data, report: CheckReport) -> None:
    """Check 10 (code part): no sentence is repeated or broken at a chunk edge."""
    for edge, a, b in _pairs_at_edges(data.sentences, data.episode.chunk_edges):
        if normalize(a.text) == normalize(b.text):
            report.add(10, "warning",
                       f"same text as {a.sentence_id} at chunk edge {edge}: repeated?", b.sentence_id)
        elif a.speaker_id == b.speaker_id and b.start - a.end <= EDGE_TOLERANCE:
            report.add(10, "warning",
                       f"follows {a.sentence_id} (same speaker) with no pause at chunk edge {edge}: "
                       "one sentence broken in two?", b.sentence_id)


def check_events_at_edges(data, report: CheckReport) -> None:
    """Check 11: no event is split at a chunk edge."""
    groups = defaultdict(list)
    for e in data.events:
        groups[(e.type, e.speaker_id)].append(e)
    for events in groups.values():
        events.sort(key=lambda e: e.start)
        for edge, a, b in _pairs_at_edges(events, data.episode.chunk_edges):
            if b.start - a.end <= EDGE_TOLERANCE:
                report.add(11, "warning",
                           f"continues {a.event_id} across chunk edge {edge}: one event split in two?",
                           b.event_id)
