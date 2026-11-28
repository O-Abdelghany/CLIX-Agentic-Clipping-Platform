"""Stage 2, Pass 1: the skeleton (topic segments, threads, entities), in window mode.

The model reads the episode in windows that fit PASS1_WINDOW_TOKENS. Each window may end
with an "unfinished" segment; the next window starts again at that segment's first
sentence so no topic is cut by the window edge. Memory (thread names, entities, recent
segments) is carried from window to window. After the last window, one merge call joins
neighbours that are one topic and duplicate names. Code then adds IDs (SEG01..) and times.

Never raises on bad model output: problems become StageError records.
"""

from typing import Callable

from app.config import LONG_TOPIC_FRACTION, PASS1_WINDOW_TOKENS
from app.llm import LLMError, LLMRateLimitError, call_model, last_model
from app.schemas.stage2 import (Entity, MergeOutput, Pass1Output, Segment, Skeleton,
                                SkeletonSegment, StageError)
from app.stage2 import prompts
from app.stage2.lines import estimate_tokens, short_line
from app.stage2.prep import Stage1Data
from app.stage2.validate import validate_pass1

Ask = Callable  # (prompt, schema, system=...) -> schema instance


def window_end(lines: list[str], start: int, budget: int,
               count: Callable[[str], int] = estimate_tokens) -> int:
    """Index of the last line of a window starting at `start` (at least one line)."""
    used, end = 0, start
    for i in range(start, len(lines)):
        used += count(lines[i]) + 1  # +1 for the line break
        if used > budget and i > start:
            break
        end = i
    return end


def _memory(segments: list[SkeletonSegment], entities: list[Entity]) -> str:
    if not segments:
        return "This is the start of the episode."
    threads = sorted({s.thread for s in segments if s.thread})
    recent = "\n".join(f"- [{s.kind}] {s.thread or '-'} | {s.title}: {s.summary}" for s in segments[-3:])
    known = "\n".join(f"- {e.name}: {e.intro}" for e in entities) or "- none yet"
    return (f"MEMORY FROM EARLIER PARTS\nThread names used so far: {', '.join(threads) or 'none'}\n"
            f"Last segments:\n{recent}\nEntities found so far:\n{known}\n")


def normalize_segments(segs: list[SkeletonSegment], ids: list[str]) -> list[SkeletonSegment] | None:
    """Make segments cover `ids` in order with no gaps or overlaps, keeping each start.

    Code fixes boundary numbers; meaning (titles, kinds) stays the model's. Returns None
    when an ID is unknown (that needs the model again).
    """
    pos = {sid: i for i, sid in enumerate(ids)}
    if any(s.start_id not in pos or s.end_id not in pos for s in segs) or not segs:
        return None
    ordered = sorted(segs, key=lambda s: pos[s.start_id])
    starts, kept = set(), []
    for s in ordered:  # drop segments that start at the same sentence
        if pos[s.start_id] not in starts:
            starts.add(pos[s.start_id])
            kept.append(s)
    fixed = []
    for k, s in enumerate(kept):
        first = 0 if k == 0 else pos[s.start_id]
        last = pos[kept[k + 1].start_id] - 1 if k + 1 < len(kept) else len(ids) - 1
        fixed.append(s.model_copy(update={"start_id": ids[first], "end_id": ids[last]}))
    return fixed


def _ask_window(ask: Ask, data: Stage1Data, lines: list[str], ids: list[str], first: int, last: int,
                is_last: bool, memory: str, errors: list[StageError], step: str) -> Pass1Output | None:
    window_ids = ids[first:last + 1]
    rule = prompts.LAST_WINDOW_RULE if is_last else prompts.UNFINISHED_RULE.format(last_id=ids[last])
    prompt = prompts.PASS1_WINDOW.format(memory=memory, first_id=ids[first], last_id=ids[last],
                                         unfinished_rule=rule, lines="\n".join(lines[first:last + 1]))
    for attempt in range(2):
        try:
            out = ask(prompt, Pass1Output, system=prompts.COMMON)
        except LLMRateLimitError:
            raise  # out of quota: stop the job instead of failing every window
        except LLMError as exc:
            errors.append(StageError(step=step, message=f"model call failed: {exc}"))
            return None
        problems = validate_pass1(out, window_ids)
        if not problems:
            return out
        fixed = normalize_segments(out.segments, window_ids)
        if fixed is not None:
            errors.append(StageError(step=step, message=f"segment boundaries fixed in code: "
                                     f"{'; '.join(p.message for p in problems[:3])}"))
            known = set(window_ids)
            entities = [e for e in out.entities if e.first_mention_id in known]
            return out.model_copy(update={"segments": fixed, "entities": entities})
        listed = "\n".join(f"- {p.item_id}: {p.message}" for p in problems[:20])
        prompt = prompt + "\n\n" + prompts.PASS2_FIX.format(problems=listed)
    errors.append(StageError(step=step, message="answer still had unknown sentence IDs after one retry"))
    return None


def _fallback(ids: list[str], first: int, last: int) -> SkeletonSegment:
    return SkeletonSegment(start_id=ids[first], end_id=ids[last], title="(not segmented)",
                           summary="Pass 1 failed for this part; see errors.", thread=None, kind="other")


def _apply_merge(segs: list[SkeletonSegment], entities: list[Entity], merge: MergeOutput,
                 errors: list[StageError]) -> tuple[list[SkeletonSegment], list[Entity]]:
    threads = {a.alias: a.canonical for a in merge.thread_aliases}
    segs = [s.model_copy(update={"thread": threads.get(s.thread, s.thread)}) for s in segs]
    bad = [n for n in merge.merge_with_next if not 1 <= n < len(segs)]
    if bad:
        errors.append(StageError(step="pass1 merge", message=f"ignored bad segment numbers {bad}"))
    joined: list[SkeletonSegment] = []
    joins = set()
    for n in merge.merge_with_next:
        if 1 <= n < len(segs):
            a, b = segs[n - 1].kind, segs[n].kind
            if a != b and "ad" in (a, b):
                errors.append(StageError(step="pass1 merge",
                                         message=f"did not join segment {n} ({a}) with {n + 1} ({b})"))
            else:
                joins.add(n)
    for number, s in enumerate(segs, start=1):
        if joined and (number - 1) in joins:
            prev = joined[-1]
            joined[-1] = prev.model_copy(update={"end_id": s.end_id,
                                                  "summary": f"{prev.summary} {s.summary}".strip()})
        else:
            joined.append(s)
    aliases = {a.alias.casefold(): a.canonical.casefold() for a in merge.entity_aliases}
    names = {e.name.casefold() for e in entities}
    kept = [e for e in entities
            if not (e.name.casefold() in aliases and aliases[e.name.casefold()] in names
                    and aliases[e.name.casefold()] != e.name.casefold())]
    return joined, kept


def run_pass1(data: Stage1Data, ask: Ask = call_model, window_tokens: int = PASS1_WINDOW_TOKENS,
              count: Callable[[str], int] = estimate_tokens
              ) -> tuple[Skeleton, list[Entity], list[StageError]]:
    lines = [short_line(s) for s in data.sentences]
    ids = [s.sentence_id for s in data.sentences]
    pos = {sid: i for i, sid in enumerate(ids)}
    segs: list[SkeletonSegment] = []
    entities: list[Entity] = []
    errors: list[StageError] = []
    summary = None
    start, window_no, succeeded = 0, 0, 0
    seg_models: dict[str, str | None] = {}  # segment start_id -> model that made it
    while start < len(ids):
        window_no += 1
        last = window_end(lines, start, window_tokens, count)
        is_last = last == len(ids) - 1
        out = _ask_window(ask, data, lines, ids, start, last, is_last, _memory(segs, entities),
                          errors, f"pass1 window {window_no}")
        if out is None:
            segs.append(_fallback(ids, start, last))
            start = last + 1
            continue
        succeeded += 1
        for s in out.segments:
            seg_models[s.start_id] = last_model()
        summary = out.episode_summary or summary
        seen = {e.name.casefold() for e in entities}
        for e in out.entities:
            if e.name.casefold() not in seen and e.first_mention_id in pos:
                entities.append(e)
                seen.add(e.name.casefold())
        window_segs = out.segments
        tail = window_segs[-1]
        if is_last or not tail.unfinished:
            segs.extend(s.model_copy(update={"unfinished": False}) for s in window_segs)
            start = last + 1
            continue
        tail_tokens = sum(count(lines[i]) + 1 for i in range(pos[tail.start_id], last + 1))
        if pos[tail.start_id] == start or tail_tokens > LONG_TOPIC_FRACTION * window_tokens:
            # Long-topic rule: close it at the window edge so the loop moves forward.
            segs.extend(s.model_copy(update={"unfinished": False}) for s in window_segs)
            start = last + 1
        else:
            segs.extend(window_segs[:-1])
            start = pos[tail.start_id]

    if window_no > 1 and succeeded:
        listing = "\n".join(f"{n}. [{s.kind}] {s.thread or '-'} | {s.title}: {s.summary}"
                            for n, s in enumerate(segs, start=1))
        known = "\n".join(f"- {e.name}: {e.intro}" for e in entities) or "- none"
        try:
            merge = ask(prompts.PASS1_MERGE.format(segments=listing, entities=known), MergeOutput,
                        system=prompts.COMMON)
            segs, entities = _apply_merge(segs, entities, merge, errors)
            summary = merge.episode_summary or summary
        except LLMError as exc:
            errors.append(StageError(step="pass1 merge", message=f"model call failed: {exc}"))

    by_id = {s.sentence_id: s for s in data.sentences}
    final = [Segment(id=f"SEG{n:02d}", start_id=s.start_id, end_id=s.end_id,
                     start=by_id[s.start_id].start, end=by_id[s.end_id].end, title=s.title,
                     summary=s.summary, thread=s.thread, kind=s.kind,
                     model=seg_models.get(s.start_id))
             for n, s in enumerate(segs, start=1)]
    skeleton = Skeleton(episode_id=data.episode.episode_id, episode_summary=summary, segments=final)
    return skeleton, entities, errors
