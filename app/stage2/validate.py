"""Code checks on model pass output: every ID exists and things are in order.

Each validator returns a list of Problem (empty = all good) and never raises.
Problem.check holds the pass number (1, 2 or 3); item_id is the ID at fault.
The model answers with sentence IDs; code checks them here before using them.
"""

from app.schemas.stage2 import Pass1Output, Pass2Output, Pass3Output, Span
from app.stage2.report import Problem


class _Checker:
    def __init__(self, pass_no: int, sentence_ids: list[str]):
        self.pass_no = pass_no
        self.order = {sid: i for i, sid in enumerate(sentence_ids)}
        self.problems: list[Problem] = []

    def add(self, item_id, message):
        self.problems.append(Problem(self.pass_no, "error", item_id, message))

    def known(self, sid, where) -> bool:
        if sid not in self.order:
            self.add(sid, f"unknown sentence ID in {where}")
            return False
        return True

    def span_ok(self, start, end, where) -> bool:
        """Both IDs exist and start comes before or at end."""
        # "&" (not "and") so both IDs are checked and both reported when unknown.
        if not (self.known(start, where) & self.known(end, where)):
            return False
        if self.order[start] > self.order[end]:
            self.add(start, f"{where}: starts after it ends ({start} > {end})")
            return False
        return True


def validate_pass1(out: Pass1Output, sentence_ids: list[str]) -> list[Problem]:
    c = _Checker(1, sentence_ids)
    spans = []
    for seg in out.segments:
        if c.span_ok(seg.start_id, seg.end_id, f"segment {seg.title!r}"):
            spans.append((c.order[seg.start_id], c.order[seg.end_id]))
    for e in out.entities:
        c.known(e.first_mention_id, f"entity {e.name!r}")
    if len(spans) == len(out.segments):
        # Segments must be in order and cover every sentence: no gaps, no overlaps.
        expected = 0
        for start, end in spans:
            if start > expected:
                c.add(sentence_ids[expected], f"not in any segment (gap before {sentence_ids[start]})")
            elif start < expected:
                c.add(sentence_ids[start], "in two segments (overlap) or segments out of order")
            expected = max(expected, end + 1)
        if expected < len(sentence_ids):
            c.add(sentence_ids[expected], "not in any segment (after the last segment)")
    return c.problems


def validate_pass2(out: Pass2Output, sentence_ids: list[str], event_ids: list[str]) -> list[Problem]:
    c = _Checker(2, sentence_ids)
    events = set(event_ids)
    for q in out.questions:
        if not c.known(q.question_id, "question"):
            continue
        if (q.answer_start_id is None) != (q.answer_end_id is None):
            c.add(q.question_id, "answer has only one of start/end")
        elif q.answer_start_id is not None and c.span_ok(q.answer_start_id, q.answer_end_id, "answer"):
            if c.order[q.answer_start_id] <= c.order[q.question_id]:
                c.add(q.question_id, f"answer {q.answer_start_id} does not come after the question")
    for m in out.moments:
        where = f"moment {m.start_id}-{m.end_id}"
        moment_ok = c.span_ok(m.start_id, m.end_id, where)
        last_end = None
        for name in ("setup", "point", "landing"):
            part: Span | None = getattr(m.parts, name)
            if part is None or not c.span_ok(part.start_id, part.end_id, f"{where} {name}"):
                continue
            ps, pe = c.order[part.start_id], c.order[part.end_id]
            if moment_ok and (ps < c.order[m.start_id] or pe > c.order[m.end_id]):
                bad = part.start_id if ps < c.order[m.start_id] else part.end_id
                c.add(bad, f"{where}: {name} is outside the moment")
            if last_end is not None and ps < last_end:
                c.add(part.start_id, f"{where}: {name} comes before the previous part")
            last_end = pe
        for h in m.hook_candidates:
            c.known(h.sentence_id, f"{where} hook")
        for n in m.needs_context:
            c.known(n.sentence_id, f"{where} needs_context")
            if n.points_to is not None:
                c.known(n.points_to, f"{where} needs_context points_to")
        for r in m.reactions:
            if r.sentence_id is None and r.event_id is None:
                c.add(m.start_id, f"{where}: a {r.type} reaction needs a sentence or an event")
            if r.sentence_id is not None:
                c.known(r.sentence_id, f"{where} reaction")
            if r.event_id is not None and r.event_id not in events:
                c.add(r.event_id, f"unknown event ID in {where} reaction")
            for t in r.trigger_ids:
                c.known(t, f"{where} reaction trigger")
    for ref in out.unresolved_references:
        c.known(ref.sentence_id, f"reference {ref.ref_id}")
    return c.problems


def validate_pass3(out: Pass3Output, sentence_ids: list[str], segment_ids: list[str]) -> list[Problem]:
    c = _Checker(3, sentence_ids)
    seg_order = {sid: i for i, sid in enumerate(segment_ids)}
    for link in out.links:
        where = f"{link.type} link"
        if link.source_id is not None and link.target_id is not None:
            if not (c.known(link.source_id, where) & c.known(link.target_id, where)):
                continue
            source, target = c.order[link.source_id], c.order[link.target_id]
            item = link.source_id
        elif link.source_segment is not None and link.target_segment is not None:
            missing = [s for s in (link.source_segment, link.target_segment) if s not in seg_order]
            for s in missing:
                c.add(s, f"unknown segment ID in {where}")
            if missing:
                continue
            source, target = seg_order[link.source_segment], seg_order[link.target_segment]
            item = link.source_segment
        else:
            c.add(link.source_id or link.source_segment,
                  f"{where} needs both ends (two sentences or two segments)")
            continue
        if link.type == "refers_to" and not target < source:
            c.add(item, "refers_to must point back to something earlier")
        elif link.type != "refers_to" and not target > source:
            c.add(item, f"{link.type} must point forward to something later")
    return c.problems
