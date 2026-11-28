"""Stage 2, Pass 3: link parts of the episode (refers_to, answers, continues, sets_up).

Input: unresolved references and unanswered questions from Pass 2, the entities, the
segment list, and same-thread segment pairs that code proposes as "continues" candidates.
Code checks every link (IDs exist, direction is right), asks once more on problems, drops
links that are still wrong, and fills `points_to` in the matching needs_context flags.
Reference IDs are made unique per episode first (R1 in SEG11 becomes SEG11-R1).
"""

from app.llm import LLMError, LLMRateLimitError, call_model, last_model
from app.schemas.stage2 import Link, Pass3Output, StageError
from app.stage2 import prompts
from app.stage2.validate import validate_pass3


def _qualify_refs(details):
    out = []
    for d in details:
        refs = [r.model_copy(update={"ref_id": r.ref_id if r.ref_id.startswith(f"{d.segment_id}-")
                                     else f"{d.segment_id}-{r.ref_id}"})
                for r in d.unresolved_references]
        out.append(d.model_copy(update={"unresolved_references": refs}))
    return out


def _thread_pairs(skeleton) -> list[tuple[str, str]]:
    last_seen, pairs = {}, []
    for s in skeleton.segments:
        if s.thread:
            if s.thread in last_seen:
                pairs.append((last_seen[s.thread], s.id))
            last_seen[s.thread] = s.id
    return pairs


def run_pass3(data, skeleton, entities, details, ask=call_model):
    """Returns (links, details with points_to filled, errors, model that made the links)."""
    details = _qualify_refs(details)
    refs = [(d.segment_id, r) for d in details for r in d.unresolved_references]
    open_questions = [(d.segment_id, q) for d in details for q in d.questions if q.answer_start_id is None]
    pairs = _thread_pairs(skeleton)
    if not refs and not open_questions and not pairs:
        return [], details, [], None

    ids = [s.sentence_id for s in data.sentences]
    seg_ids = [s.id for s in skeleton.segments]
    prompt = prompts.PASS3_LINK.format(
        segments="\n".join(f"{s.id} [{s.kind}] {s.thread or '-'} | {s.title}: {s.summary} "
                           f"(lines {s.start_id}..{s.end_id})" for s in skeleton.segments),
        entities="\n".join(f"- {e.name} ({e.first_mention_id}): {e.intro}" for e in entities) or "- none",
        references="\n".join(f"- {r.ref_id}, {r.sentence_id}, \"{r.phrase}\", {seg}" for seg, r in refs)
        or "- none",
        questions="\n".join(f"- {q.question_id}, {seg}" for seg, q in open_questions) or "- none",
        candidates="\n".join(f"- {a} -> {b}" for a, b in pairs) or "- none")
    errors: list[StageError] = []
    out = None
    for _ in range(2):
        try:
            out = ask(prompt, Pass3Output, system=prompts.COMMON)
            model = last_model()
        except LLMRateLimitError:
            raise
        except LLMError as exc:
            return [], details, [StageError(step="pass3", message=f"model call failed: {exc}")], None
        problems = validate_pass3(out, ids, seg_ids)
        if not problems:
            break
        listed = "\n".join(f"- {p.item_id}: {p.message}" for p in problems[:20])
        prompt = prompt + "\n\n" + prompts.PASS2_FIX.format(problems=listed)
    links: list[Link] = [l for l in out.links if not validate_pass3(Pass3Output(links=[l]), ids, seg_ids)]
    if len(links) < len(out.links):
        errors.append(StageError(step="pass3", message=f"dropped {len(out.links) - len(links)} "
                                 "link(s) with unknown IDs or the wrong direction after one retry"))

    # Fill points_to for the needs_context flags that a refers_to link resolved.
    resolved = {}
    by_ref = {r.ref_id: (seg, r) for seg, r in refs}
    for l in links:
        if l.type == "refers_to" and l.ref_id in by_ref:
            seg, r = by_ref[l.ref_id]
            resolved[(seg, r.sentence_id)] = l.target_id
        elif l.type == "refers_to" and l.source_id:
            resolved.setdefault(("*", l.source_id), l.target_id)
    filled = []
    for d in details:
        moments = []
        for m in d.moments:
            flags = [n if n.points_to else n.model_copy(update={
                "points_to": resolved.get((d.segment_id, n.sentence_id)) or resolved.get(("*", n.sentence_id))})
                for n in m.needs_context]
            moments.append(m.model_copy(update={"needs_context": flags}))
        filled.append(d.model_copy(update={"moments": moments}))
    return links, filled, errors, model
