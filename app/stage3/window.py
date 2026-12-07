"""Stage 3 window rules (plain code, no model). Rubric v2, section A and build rule C1.

From a Stage 2 moment, shape the clip window:
- Start and end on full sentences (windows are sentence ID ranges, so always true).
- If the clip starts in the middle of an answer, start at the question instead.
- If a question is inside the clip, its answer must end inside too (extend the end,
  at most MAX_ANSWER_EXTENSION_SECONDS; otherwise reject the candidate).
- Follow needs_context flags back at most MAX_CONTEXT_EXTENSION_SECONDS; farther context
  is not included and becomes a flag for scoring and the title.
- No ads: an extension that would include an ad is undone; a moment that overlaps an
  ad is shrunk to its longest part without the ad if that keeps at least half of its
  sentences, otherwise rejected.
- A clip that starts mid-answer is moved back to its question only when the question is
  at most MAX_ANSWER_EXTENSION_SECONDS earlier; otherwise it keeps its start and is flagged.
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
    flags = []
    if _has_ad(ctx, m_start, m_end):
        runs, run = [], []
        for i in range(m_start, m_end + 1):
            if i in ctx.ad:
                if run:
                    runs.append(run)
                run = []
            else:
                run.append(i)
        if run:
            runs.append(run)
        best = max(runs, key=len) if runs else []
        if 2 * len(best) < m_end - m_start + 1:
            return f"moment {moment.id} is mostly an ad or sponsor read"
        m_start, m_end = best[0], best[-1]
        flags.append(f"shrunk to {ctx.sentences[m_start].sentence_id}..{ctx.sentences[m_end].sentence_id} "
                     "to leave out an ad or sponsor read")
    start, end = m_start, m_end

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
                if ctx.time(start, "start") - ctx.time(qi, "start") <= MAX_ANSWER_EXTENSION_SECONDS:
                    try_start(qi, f"question {q.question_id}")
                else:
                    flags.append(f"starts mid-answer: question {q.question_id} is too far back "
                                 "to include; check it makes sense without it")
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
    # Silence and music stretches inside the clip; overlapping ones are joined so the
    # same seconds are never cut twice.
    spans = []
    for e in sorted(ctx.data.events, key=lambda e: e.start):
        if e.type in ("silence", "music") and e.start >= t0 and e.end <= t1:
            if spans and e.start <= spans[-1][1]:
                spans[-1][1] = max(spans[-1][1], e.end)
            else:
                spans.append([e.start, e.end, e.type, e.event_id])
    half = TRIM_KEEP_SECONDS / 2
    edits = [Edit(type=f"trim_{kind}", start=round(a + half, 3), end=round(b - half, 3), event_id=eid)
             for a, b, kind, eid in spans if b - a > TRIM_MIN_SECONDS]
    return Window(start_id=ctx.sentences[start].sentence_id, end_id=ctx.sentences[end].sentence_id,
                  start=t0, end=t1, edits=edits, flags=list(dict.fromkeys(flags)))
