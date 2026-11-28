"""Stage 3 window rules (plain code, no model). Rubric v2, section A and build rule C1.

From a Stage 2 moment, shape the clip window:
- Start and end on full sentences (windows are sentence ID ranges, so always true).
- If the clip starts in the middle of an answer, start at the question instead.
- If a question is inside the clip, its answer must end inside too (extend the end,
  at most MAX_ANSWER_EXTENSION_SECONDS; otherwise reject the candidate).
- Follow needs_context flags back at most MAX_CONTEXT_EXTENSION_SECONDS; farther context
  is not included and becomes a flag for scoring and the title.
- No ads: an extension that would include an ad is undone; a moment that itself
  overlaps an ad is rejected.
- Edit rule: silence and music-only stretches longer than TRIM_MIN_SECONDS are cut down
  to TRIM_KEEP_SECONDS (short pauses stay for joke timing).
Returns a Window, or a string with the reason when the candidate is rejected.
"""

from dataclasses import dataclass, field

from app.config import MAX_CONTEXT_EXTENSION_SECONDS, TRIM_KEEP_SECONDS, TRIM_MIN_SECONDS
from app.schemas.stage3 import Edit

MAX_ANSWER_EXTENSION_SECONDS = 60.0


@dataclass
class Window:
    start_id: str
    end_id: str
    start: float
    end: float
    edits: list[Edit] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)

    @property
    def duration(self) -> float:
        return round(self.end - self.start - sum(e.end - e.start for e in self.edits), 3)


class Stage3Context:
    """Episode-wide lookups Stage 3 needs: sentence positions, all questions, ad sentences."""

    def __init__(self, data, segments, details):
        self.data = data
        self.sentences = data.sentences
        self.pos = {s.sentence_id: i for i, s in enumerate(self.sentences)}
        self.questions = [q for d in details for q in d.questions
                          if q.answer_start_id and q.answer_end_id]
        ad_ids = {d.segment_id for d in details if d.ad} | {s.id for s in segments if s.kind == "ad"}
        self.ad = set()
        for s in segments:
            if s.id in ad_ids:
                self.ad.update(range(self.pos[s.start_id], self.pos[s.end_id] + 1))
        self.segments = segments

    def time(self, i: int, side: str) -> float:
        return getattr(self.sentences[i], side)


def _has_ad(ctx, a, b) -> bool:
    return any(i in ctx.ad for i in range(a, b + 1))


def shape_window(moment, ctx: Stage3Context):
    pos = ctx.pos
    m_start, m_end = pos[moment.start_id], pos[moment.end_id]
    if _has_ad(ctx, m_start, m_end):
        return f"moment {moment.id} overlaps an ad or sponsor read"
    start, end, flags = m_start, m_end, []

    def try_start(new_start, why):
        nonlocal start
        if new_start >= start:
            return
        if _has_ad(ctx, new_start, start - 1):
            flags.append(f"not extended back to {ctx.sentences[new_start].sentence_id} ({why}): "
                         "that would include an ad")
            return
        start = new_start

    for _ in range(3):  # extensions can trigger each other; a few rounds settle it
        before = (start, end)
        for q in ctx.questions:
            qi, a_start, a_end = pos[q.question_id], pos[q.answer_start_id], pos[q.answer_end_id]
            if a_start <= start <= a_end and qi < start:
                try_start(qi, f"question {q.question_id}")
            if start <= qi <= end and a_end > end:
                if ctx.time(a_end, "end") - ctx.time(end, "end") > MAX_ANSWER_EXTENSION_SECONDS:
                    return (f"question {q.question_id} is answered until {q.answer_end_id}, "
                            "too far after the moment")
                if _has_ad(ctx, end + 1, a_end):
                    return f"the answer to {q.question_id} runs into an ad"
                end = a_end
        if (start, end) == before:
            break

    for flag in moment.needs_context:
        if flag.points_to is None or flag.points_to not in pos:
            flags.append(f'"{flag.phrase}" ({flag.sentence_id}) depends on context Stage 2 could not find')
            continue
        target = pos[flag.points_to]
        if target >= start:
            continue
        gap = ctx.time(start, "start") - ctx.time(target, "start")
        if gap <= MAX_CONTEXT_EXTENSION_SECONDS:
            try_start(target, f'context for "{flag.phrase}"')
        else:
            flags.append(f'"{flag.phrase}" ({flag.sentence_id}) refers to {flag.points_to}, '
                         f"{gap:.0f} s earlier: too far to include")

    t0, t1 = ctx.time(start, "start"), ctx.time(end, "end")
    edits = []
    for e in ctx.data.events:
        if e.type not in ("silence", "music") or e.end - e.start <= TRIM_MIN_SECONDS:
            continue
        if e.start >= t0 and e.end <= t1:
            half = TRIM_KEEP_SECONDS / 2
            edits.append(Edit(type=f"trim_{e.type}", start=round(e.start + half, 3),
                              end=round(e.end - half, 3), event_id=e.event_id))
    edits.sort(key=lambda e: e.start)
    return Window(start_id=ctx.sentences[start].sentence_id, end_id=ctx.sentences[end].sentence_id,
                  start=t0, end=t1, edits=edits, flags=flags)
