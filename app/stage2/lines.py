"""Stage 2 preparation, step 2: turn Stage 1 data into short text lines for the model.

Pass 1 reads one short line per sentence:   S0411|SPK1|text
Pass 2 reads fuller lines with sound events written in:
    S0416|SPK2|Exactly, and Karim was celebrating every new order!  [E0103 laughter: SPK1]

Usage (prints the estimated Pass 1 size of an episode):
    python -m app.stage2.lines data/episodes/<episode_id>
"""

import math
import sys
from collections import defaultdict
from typing import Callable

from app.config import CHARS_PER_TOKEN
from app.schemas.stage1 import Event, Sentence
from app.stage2.prep import Stage1Data, load_stage1

CONTEXT_PREFIX = "(context) "


def short_line(s: Sentence) -> str:
    """ID|speaker|text. Only line breaks change (to spaces); the text is otherwise kept as is."""
    text = " ".join(s.text.splitlines())
    return f"{s.sentence_id}|{s.speaker_id}|{text}"


def pass1_text(data: Stage1Data) -> str:
    """All sentences as short lines, one per line."""
    return "\n".join(short_line(s) for s in data.sentences)


def event_marker(e: Event) -> str:
    """[E0103 laughter: SPK1] or [E0102 silence 3.4s]."""
    if e.type in ("silence", "music"):
        detail = f" {e.end - e.start:.1f}s"
    else:
        detail = ""
    who = f": {e.speaker_id}" if e.speaker_id else ""
    return f"[{e.event_id} {e.type}{detail}{who}]"


def _markers_by_sentence(data: Stage1Data) -> dict[int, list[str]]:
    """Attach each event to the last sentence that starts at or before it (or the first sentence)."""
    starts = [s.start for s in data.sentences]
    attached = defaultdict(list)
    if not starts:
        return attached
    for e in sorted(data.events, key=lambda e: e.start):
        index = max(0, sum(1 for st in starts if st <= e.start) - 1)
        attached[index].append(event_marker(e))
    return attached


def pass2_lines(data: Stage1Data, start_id: str, end_id: str, context: int = 3) -> list[str]:
    """Lines for one segment (start_id..end_id) plus `context` sentences on each side.

    Context lines start with "(context) ". Raises ValueError for an unknown ID,
    because the IDs come from code (already validated), not from the model.
    """
    index = {s.sentence_id: i for i, s in enumerate(data.sentences)}
    for sid in (start_id, end_id):
        if sid not in index:
            raise ValueError(f"unknown sentence ID {sid}")
    first, last = index[start_id], index[end_id]
    if first > last:
        raise ValueError(f"range starts at {start_id}, after its end {end_id}")
    markers = _markers_by_sentence(data)
    lines = []
    for i in range(max(0, first - context), min(len(data.sentences), last + context + 1)):
        line = short_line(data.sentences[i])
        if markers.get(i):
            line += "  " + " ".join(markers[i])
        if not first <= i <= last:
            line = CONTEXT_PREFIX + line
        lines.append(line)
    return lines


def estimate_tokens(text: str) -> int:
    """Rough estimate: CHARS_PER_TOKEN characters per token (measured on mixed Arabic/English
    with Gemma). For an exact number use app.llm.count_tokens."""
    return math.ceil(len(text) / CHARS_PER_TOKEN)


def describe_pass1_size(data: Stage1Data,
                        count_tokens: Callable[[str], int] = estimate_tokens) -> str:
    text = pass1_text(data)
    return (f"{len(data.sentences)} sentences, {len(text)} characters, "
            f"about {count_tokens(text)} tokens (estimated) for Pass 1")


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: python -m app.stage2.lines <episode folder>")
        return 2
    data, report = load_stage1(argv[0])
    if getattr(sys.stdout, "reconfigure", None):
        sys.stdout.reconfigure(encoding="utf-8")
    if not report.ok:
        print("Stage 1 files have errors; fix them first:")
        print(report.summary())
        return 1
    print(describe_pass1_size(data))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
