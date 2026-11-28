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

VOICE_UNITS = ("loudness", "speaking_speed", "pitch_variation")
VOICE_STEP_RANGE = (0.5, 2.0)  # seconds; points should come "about every second"


def run_checks(data, report: CheckReport) -> None:
    """Run checks 3-11 on loaded Stage 1 data (an app.stage2.prep.Stage1Data)."""
    check_allowed_values(data, report)
    check_times(data, report)
    check_ids_and_order(data, report)
    check_confidence(data, report)
    check_speakers(data, report)
    check_word_times(data, report)
    check_untimed_words(data, report)
    check_voice(data, report)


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


def check_times(data, report: CheckReport) -> None:
    """Check 3: times are inside the episode, and each end is after its start."""
    duration = data.episode.duration
    for item_id, start, end in _timed_items(data):
        if not (0 <= start < end <= duration):
            # Report word problems under their sentence ID, so they are easy to find.
            report.add(
                3, "error",
                f"bad time range {start}-{end} (episode is 0-{duration})",
                item_id.split(" word ")[0],
            )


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
