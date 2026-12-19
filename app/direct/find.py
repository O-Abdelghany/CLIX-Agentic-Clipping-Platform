"""Stage 3 architecture 2 ("direct"): an LLM reads big chunks of the episode and returns clips.

Team plan (2026-12-19): two Stage 3 architectures are kept and compared on the FINAL clips:
  1. scorer -> builder -> checker  (app/builder, app/checker)
  2. direct finder -> checker       (this file)
Architecture 2 skips the scorer: the episode is cut into chunks of DIRECT_CHUNK_SECONDS that
overlap by DIRECT_CHUNK_OVERLAP_SECONDS, and ONE model call per chunk returns up to
DIRECT_MAX_CLIPS_PER_CHUNK clips (start and end sentence IDs + optional cold open), best first.
Code then does exactly what the builder's Step 3 does (trims, cold-open rules, hard checks), so
the clips come out in the same BuiltClip format and go through the same checker.
"""

from dataclasses import dataclass

from app.builder.build import Ask, finish_clip, format_lines
from app.config import (CLIP_MAX_SECONDS, CLIP_MIN_SECONDS, DIRECT_CHUNK_OVERLAP_SECONDS,
                        DIRECT_CHUNK_SECONDS, DIRECT_MAX_CLIPS_PER_CHUNK)
from app.direct import prompts
from app.llm import LLMError, LLMRateLimitError, last_model
from app.schemas.builder import BuiltClip, DirectAnswer, FoundClip, SourceWindow
from app.schemas.stage1 import Event, Sentence

SCORER_NAME = "direct"


@dataclass
class Chunk:
    start: float
    end: float
    sentences: list[Sentence]
    events: list[Event]


def make_chunks(sentences: list[Sentence], events: list[Event],
                size: float = DIRECT_CHUNK_SECONDS,
                overlap: float = DIRECT_CHUNK_OVERLAP_SECONDS) -> list[Chunk]:
    """Cut the episode into overlapping time chunks. A sentence belongs to every chunk its middle
    falls in; the last chunk runs to the end of the episode. Empty chunks are skipped."""
    if not sentences:
        return []
    if overlap >= size:
        raise ValueError("chunk overlap must be smaller than the chunk size")
    last_end = max(s.end for s in sentences)
    chunks, t = [], 0.0
    while True:
        end = t + size
        final = end >= last_end
        inside = [s for s in sentences if t <= (s.start + s.end) / 2 < (float("inf") if final else end)]
        if inside:
            lo, hi = inside[0].start, inside[-1].end
            chunks.append(Chunk(start=t, end=min(end, last_end) if not final else last_end,
                                sentences=inside,
                                events=[e for e in events if e.end > lo and e.start < hi]))
        if final:
            return chunks
        t += size - overlap


def clip_problem(chunk: Chunk, found: FoundClip) -> str | None:
    index = {s.sentence_id: i for i, s in enumerate(chunk.sentences)}
    for sid in (found.start_id, found.end_id):
        if sid not in index:
            return f"{sid} is not one of the sentence IDs shown"
    if index[found.start_id] > index[found.end_id]:
        return f"start {found.start_id} comes after end {found.end_id}"
    return None


def find_in_chunk(chunk: Chunk, ask: Ask, max_clips: int = DIRECT_MAX_CLIPS_PER_CHUNK):
    """One model call (plus one retry if some IDs are bad).
    Returns (usable FoundClips best first, list of problems with dropped ones)."""
    lines = format_lines(chunk.sentences, chunk.events)
    minutes = (chunk.sentences[-1].end - chunk.sentences[0].start) / 60

    def prompt(feedback=""):
        return prompts.FIND.format(lines=lines, minutes=minutes, max_clips=max_clips,
                                   min_s=CLIP_MIN_SECONDS, max_s=CLIP_MAX_SECONDS,
                                   feedback=feedback)

    answer = ask(prompt(), DirectAnswer, system=prompts.SYSTEM)
    problems = [(f, clip_problem(chunk, f)) for f in answer.clips]
    bad = [f"- {f.start_id}..{f.end_id}: {p}" for f, p in problems if p]
    if bad:
        answer = ask(prompt(prompts.FIX.format(problems="\n".join(bad))), DirectAnswer,
                     system=prompts.SYSTEM)
        problems = [(f, clip_problem(chunk, f)) for f in answer.clips]
    good = [f for f, p in problems if not p][:max_clips]
    dropped = [f"{f.start_id}..{f.end_id}: {p}" for f, p in problems if p]
    if len(answer.clips) - len(dropped) > max_clips:
        dropped.append(f"{len(answer.clips) - len(dropped) - max_clips} extra clips beyond {max_clips} ignored")
    return good, dropped


def to_clip(chunk: Chunk, found: FoundClip, episode_id: str, clip_id: str,
            model: str | None) -> BuiltClip:
    """Same Step 3 as the builder: trims, cold-open rules, hard checks, same record format."""
    index = {s.sentence_id: i for i, s in enumerate(chunk.sentences)}
    clip = chunk.sentences[index[found.start_id]:index[found.end_id] + 1]
    return finish_clip(clip, clip_id=clip_id, episode_id=episode_id,
                       source=SourceWindow(start=chunk.start, end=chunk.end, score=None,
                                           scorer=SCORER_NAME),
                       reason=found.reason, picked_by=SCORER_NAME, model=model,
                       cold_id=found.cold_open_id)


def find_clips(sentences: list[Sentence], events: list[Event], episode_id: str, ask: Ask,
               chunks: list[Chunk] | None = None):
    """All chunks of one episode. Returns (clips in preference order, errors).
    Model errors are recorded per chunk; LLMRateLimitError stops early (recorded too)."""
    clips, errors = [], []
    for k, chunk in enumerate(chunks if chunks is not None else make_chunks(sentences, events), 1):
        where = f"chunk {k} ({chunk.start:g}-{chunk.end:g} s)"
        try:
            found, dropped = find_in_chunk(chunk, ask)
        except LLMRateLimitError as exc:
            errors.append(f"{where}: stopped, model rate limit ({exc})")
            break
        except LLMError as exc:
            errors.append(f"{where}: model call failed: {exc}")
            continue
        errors += [f"{where}: dropped {d}" for d in dropped]
        model = last_model()
        for f in found:
            clips.append(to_clip(chunk, f, episode_id, f"DCLIP{len(clips) + 1:02d}", model))
    return clips, errors
