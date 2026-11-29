"""Stage 2, Pass 2: describe each segment in detail (one model call per segment).

For each segment the model sees the segment's lines with sound events written in, a few
context lines on each side, the skeleton and the entities. Code then:
- checks every ID (exists, inside the lines the worker saw, parts in order, answers after
  questions); asks once more on problems; then drops only the broken items,
- repairs moments that a segment edge cut in two (app/stage2/repair.py),
- adds moment IDs (SEG11-M01), times, energy and reaction strength (app/stage2/signals.py).
Segments run in parallel threads (PASS2_WORKERS); the model gateway handles rate limits.
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from app.config import PASS2_CONTEXT_SENTENCES, PASS2_WORKERS
from app.llm import LLMError, LLMRateLimitError, call_model, last_model
from app.schemas.stage2 import (Entity, Moment, Parts, Pass2Output, Question, SegmentDetail,
                                Skeleton, StageError, StoredMoment, StoredReaction)
from app.stage2 import prompts
from app.stage2.lines import CONTEXT_PREFIX, pass2_lines
from app.stage2.prep import Stage1Data
from app.stage2.report import Problem
from app.stage2.signals import SignalIndex
from app.stage2.validate import validate_pass2


@dataclass
class Draft:
    """One segment's checked Pass 2 answer, before IDs, times and signals are added."""
    ad: bool = False
    questions: list[Question] = field(default_factory=list)
    moments: list[Moment] = field(default_factory=list)
    references: list = field(default_factory=list)
    repaired: set = field(default_factory=set)  # id() of moments made by edge repair
    model: str | None = None  # the model that described this segment
    moment_models: dict = field(default_factory=dict)  # id(moment) -> model (edge repair)


class DetailContext:
    def __init__(self, data: Stage1Data, skeleton: Skeleton, entities: list[Entity], ask,
                 context: int):
        self.data, self.skeleton, self.ask, self.context = data, skeleton, ask, context
        self.ids = [s.sentence_id for s in data.sentences]
        self.pos = {sid: i for i, sid in enumerate(self.ids)}
        self.event_ids = [e.event_id for e in data.events]
        self.events = {e.event_id: e for e in data.events}
        self.signals = SignalIndex(data)
        self.skeleton_text = "\n".join(f"{s.id} [{s.kind}] {s.thread or '-'} | {s.title}"
                                       for s in skeleton.segments)
        self.labels: dict[str, str | None] = {}  # describe() label -> model that answered
        self.entities_text = "\n".join(f"- {e.name} ({e.first_mention_id}): {e.intro}"
                                       for e in entities) or "- none"

    # ---------- checking ----------

    def problems(self, out: Pass2Output, visible: set, inside: set) -> list[Problem]:
        """Existence/order checks on the whole episode, plus "inside what the worker saw"."""
        found = validate_pass2(out, self.ids, self.event_ids)

        def outside(sid, where, allowed=visible):
            if sid is not None and sid in self.pos and sid not in allowed:
                found.append(Problem(2, "error", sid, f"{where}: not in the lines you were given"))
        for q in out.questions:
            outside(q.question_id, "question", inside)
            outside(q.answer_start_id, "answer")
            outside(q.answer_end_id, "answer")
        for m in out.moments:
            outside(m.start_id, "moment start", inside)  # must start in this segment
            for sid in (m.start_id, m.end_id):
                outside(sid, "moment")
            for part in (m.parts.setup, m.parts.point, m.parts.landing):
                if part:
                    outside(part.start_id, "moment part")
                    outside(part.end_id, "moment part")
            for h in m.hook_candidates:
                outside(h.sentence_id, "hook")
            for r in m.reactions:
                outside(r.sentence_id, "reaction")
                for t in r.trigger_ids:
                    outside(t, "reaction trigger")
        for ref in out.unresolved_references:
            outside(ref.sentence_id, "reference")
        return found

    def _clean(self, out: Pass2Output, visible: set, inside: set) -> Pass2Output:
        """Keep the good items: drop broken sub-items, then broken moments and questions."""
        def ok(**fields) -> bool:
            return not self.problems(Pass2Output(ad=out.ad, **fields), visible, inside)

        questions = []
        for q in out.questions:
            if ok(questions=[q]):
                questions.append(q)
            elif ok(questions=[q.model_copy(update={"answer_start_id": None, "answer_end_id": None})]):
                questions.append(q.model_copy(update={"answer_start_id": None, "answer_end_id": None}))
        moments = []
        for m in out.moments:
            bare = m.model_copy(update={"hook_candidates": [], "needs_context": [], "reactions": [],
                                        "parts": Parts()})
            if not ok(moments=[bare]):
                continue
            parts = {}
            for name in ("setup", "point", "landing"):
                part = getattr(m.parts, name)
                trial = bare.model_copy(update={"parts": Parts(**{**parts, name: part})})
                parts[name] = part if part and ok(moments=[trial]) else None
            keep = bare.model_copy(update={"parts": Parts(**parts)})
            for key in ("hook_candidates", "needs_context", "reactions"):
                good = [x for x in getattr(m, key) if ok(moments=[keep.model_copy(update={key: [x]})])]
                keep = keep.model_copy(update={key: good})
            moments.append(keep)
        refs = [r for r in out.unresolved_references if ok(unresolved_references=[r])]
        return Pass2Output(ad=out.ad, questions=questions, moments=moments, unresolved_references=refs)

    # ---------- one model call ----------

    def describe(self, label: str, title: str, start_id: str, end_id: str
                 ) -> tuple[Pass2Output | None, list[StageError]]:
        lines = pass2_lines(self.data, start_id, end_id, self.context)
        visible = {line.removeprefix(CONTEXT_PREFIX).split("|", 1)[0] for line in lines}
        inside = set(self.ids[self.pos[start_id]:self.pos[end_id] + 1])
        prompt = prompts.PASS2_DETAIL.format(
            skeleton=self.skeleton_text, entities=self.entities_text, segment_id=label, title=title,
            start_id=start_id, end_id=end_id, lines="\n".join(lines))
        step = f"pass2 {label}"
        out = None
        for _ in range(2):
            try:
                out = self.ask(prompt, Pass2Output, system=prompts.COMMON)
                self.labels[label] = last_model()  # same thread as the call
            except LLMRateLimitError:
                raise  # out of quota: stop the job instead of failing every segment
            except LLMError as exc:
                return None, [StageError(step=step, message=f"model call failed: {exc}")]
            found = self.problems(out, visible, inside)
            if not found:
                return out, []
            listed = "\n".join(f"- {p.item_id}: {p.message}" for p in found[:20])
            prompt = prompt + "\n\n" + prompts.PASS2_FIX.format(problems=listed)
        cleaned = self._clean(out, visible, inside)
        return cleaned, [StageError(step=step, message="answer still had problems after one retry; "
                                    f"kept the valid items: {listed[:500]}")]

    # ---------- enrich ----------

    def store(self, segment_id: str, draft: Draft) -> SegmentDetail:
        by_id = {s.sentence_id: s for s in self.data.sentences}
        stored = []
        ordered = sorted(range(len(draft.moments)), key=lambda k: self.pos[draft.moments[k].start_id])
        for n, k in enumerate(ordered, start=1):
            m = draft.moments[k]
            start, end = by_id[m.start_id].start, by_id[m.end_id].end
            reactions = []
            for r in m.reactions:
                if r.event_id and r.event_id in self.events:
                    e = self.events[r.event_id]
                    r_start, r_end, strength = e.start, e.end, self.signals.reaction_strength(e.event_id)
                elif r.sentence_id:
                    s = by_id[r.sentence_id]
                    r_start, r_end, strength = s.start, s.end, None
                else:
                    r_start = r_end = strength = None
                reactions.append(StoredReaction(**r.model_dump(), start=r_start, end=r_end,
                                                strength=strength))
            stored.append(StoredMoment(**m.model_dump(exclude={"reactions"}), reactions=reactions,
                                       id=f"{segment_id}-M{n:02d}", segment_id=segment_id,
                                       start=start, end=end, energy=self.signals.energy(start, end),
                                       repaired=id(m) in draft.repaired,
                                       model=draft.moment_models.get(id(m), draft.model)))
        return SegmentDetail(segment_id=segment_id, ad=draft.ad, model=draft.model,
                             questions=draft.questions,
                             moments=stored, unresolved_references=draft.references)


def run_pass2(data: Stage1Data, skeleton: Skeleton, entities: list[Entity], ask=call_model,
              workers: int = PASS2_WORKERS, context: int = PASS2_CONTEXT_SENTENCES
              ) -> tuple[list[SegmentDetail], list[StageError]]:
    from app.stage2.repair import repair_edges

    ctx = DetailContext(data, skeleton, entities, ask, context)
    segments = skeleton.segments
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        results = list(pool.map(lambda s: ctx.describe(s.id, s.title, s.start_id, s.end_id), segments))
    errors: list[StageError] = []
    drafts = []
    for seg, (out, errs) in zip(segments, results):
        errors.extend(errs)
        ad = seg.kind == "ad" or bool(out and out.ad)
        drafts.append(Draft(ad=ad, model=ctx.labels.get(seg.id), questions=out.questions if out else [],
                            moments=list(out.moments) if out else [],
                            references=out.unresolved_references if out else []))
    errors.extend(repair_edges(ctx, segments, drafts))
    details = [ctx.store(seg.id, draft) for seg, draft in zip(segments, drafts)]
    return details, errors
