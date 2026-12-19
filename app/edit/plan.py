"""Stage 5: the edit plan of one clip. Code does the numbers; only the title uses a model.

For each accepted Stage 3 clip (same BuiltClip format from both architectures):
  pieces    what plays, in order: the cold open (if any), then the main part, each with its
            episode time, its video time (+ Stage 0 offset) and its time in the finished video
  captions  a few words at a time, from the Stage 1 word times, on the finished video's clock
  title     one model call that sees only the clip (optional; null is allowed)
The render step (Stage 6) only follows this plan; it makes no choices of its own.
"""

import re

from app.builder.build import format_lines
from app.checker.check import clip_sentences
from app.config import (CAPTION_BREAK_PAUSE_SECONDS, CAPTION_MAX_SECONDS, CAPTION_MAX_WORDS,
                        EDIT_LAYOUT)
from app.edit import prompts
from app.llm import LLMError, LLMRateLimitError, call_model, last_model
from app.schemas.builder import BuiltClip
from app.schemas.edit import Cue, EditPlan, Piece, TitleAnswer
from app.schemas.stage1 import Sentence

ARABIC = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
LATIN = re.compile(r"[A-Za-z]")


def _r(x: float) -> float:
    return round(x, 3)


# ---------------- pieces ----------------

def make_pieces(clip: BuiltClip, sentences: list[Sentence], video_offset: float) -> list[Piece]:
    """Play order: cold open first (if any), then the main part. Out times run back to back."""
    spans = []
    if clip.cold_open is not None:
        spans.append(("cold_open", clip.cold_open.start, clip.cold_open.end))
    spans.append(("main", clip.start, clip.end))
    pieces, out = [], 0.0
    for kind, start, end in spans:
        length = end - start
        pieces.append(Piece(kind=kind, episode_start=_r(start), episode_end=_r(end),
                            video_start=_r(start + video_offset), video_end=_r(end + video_offset),
                            out_start=_r(out), out_end=_r(out + length)))
        out += length
    return pieces


# ---------------- word times ----------------

def _spread(texts: list[str], start: float, end: float) -> list[tuple[str, float, float]]:
    """Share [start, end] among the words by their number of characters."""
    total = sum(max(1, len(t)) for t in texts) or 1
    out, t = [], start
    for text in texts:
        step = (end - start) * max(1, len(text)) / total
        out.append((text, t, t + step))
        t += step
    return out


def word_times(s: Sentence) -> list[tuple[str, float, float]]:
    """(text, start, end) for every word of the sentence, in episode time.

    Words the aligner did not time get the gap between their timed neighbours (or the sentence
    edges), shared by length. A sentence with no word list is split from its text."""
    if not s.words:
        return _spread(s.text.split(), s.start, s.end)
    out: list[tuple[str, float, float]] = []
    pending: list[str] = []
    for w in s.words:
        if w.start is None or w.end is None:
            pending.append(w.text)
            continue
        if pending:
            gap_start = out[-1][2] if out else s.start
            out += _spread(pending, gap_start, max(gap_start, w.start))
            pending = []
        out.append((w.text, w.start, w.end))
    if pending:
        gap_start = out[-1][2] if out else s.start
        out += _spread(pending, gap_start, max(gap_start, s.end))
    return out


# ---------------- captions ----------------

def text_direction(text: str) -> str:
    """"rtl" when Arabic letters are at least as many as Latin ones (and there are some)."""
    arabic, latin = len(ARABIC.findall(text)), len(LATIN.findall(text))
    return "rtl" if arabic and arabic >= latin else "ltr"


def caption_cues(pieces: list[Piece], sentences: list[Sentence],
                 max_words: int = CAPTION_MAX_WORDS, max_seconds: float = CAPTION_MAX_SECONDS,
                 break_pause: float = CAPTION_BREAK_PAUSE_SECONDS) -> list[Cue]:
    """Captions for the finished video. A word belongs to a piece when its middle is inside the
    piece. A caption never mixes two sentences or two pieces, holds at most `max_words` words,
    and is split at a pause of `break_pause` s or when it would last longer than `max_seconds`.
    Each caption takes the reading direction of its whole sentence."""
    cues: list[Cue] = []
    for p in pieces:
        groups: list[tuple[str, list[tuple[str, float, float]]]] = []
        for s in sentences:
            if s.end <= p.episode_start or s.start >= p.episode_end:
                continue
            direction = text_direction(s.text)  # the whole sentence's, so lines never flip
            group: list[tuple[str, float, float]] = []
            for text, start, end in word_times(s):
                if not p.episode_start <= (start + end) / 2 < p.episode_end:
                    continue
                a = min(max(p.out_start + start - p.episode_start, p.out_start), p.out_end)
                b = min(max(p.out_start + end - p.episode_start, p.out_start), p.out_end)
                if group and (len(group) >= max_words or a - group[-1][2] >= break_pause
                              or b - group[0][1] > max_seconds):
                    groups.append((direction, group))
                    group = []
                group.append((text, a, b))
            if group:
                groups.append((direction, group))
        for direction, g in groups:
            cues.append(Cue(start=_r(g[0][1]), end=_r(g[-1][2]),
                            text=" ".join(t for t, _, _ in g), direction=direction))
    return cues


# ---------------- title ----------------

class LLMTitler:
    """One model call per clip; the model sees only the clip's own lines, in play order."""

    def __init__(self, ask=call_model):
        self.ask = ask

    def pick(self, shown: list[Sentence]) -> str | None:
        answer = self.ask(prompts.TITLE.format(lines=format_lines(shown)), TitleAnswer,
                          system=prompts.SYSTEM)
        title = (answer.title or "").strip()
        return title or None


# ---------------- the whole plan ----------------

def plan_clip(clip: BuiltClip, sentences: list[Sentence], architecture: str, video: str | None,
              video_offset: float, titler: LLMTitler | None = None,
              layout: str = EDIT_LAYOUT) -> EditPlan:
    """Raises LLMRateLimitError (the caller stops); any other model problem becomes a note."""
    pieces = make_pieces(clip, sentences, video_offset)
    notes = []
    if video is None:
        notes.append("no source video known (stage0/source.json missing or without "
                     "video_for_render); the render step cannot cut this clip")
    title, title_model = None, None
    if titler is not None:
        try:
            title = titler.pick(clip_sentences(clip, sentences))
            title_model = last_model()
        except LLMRateLimitError:
            raise
        except LLMError as exc:
            notes.append(f"title skipped: model call failed: {exc}")
    return EditPlan(clip_id=clip.clip_id, episode_id=clip.episode_id, architecture=architecture,
                    video=video, video_offset=video_offset, layout=layout,
                    duration=pieces[-1].out_end, pieces=pieces,
                    captions=caption_cues(pieces, sentences), title=title,
                    title_model=title_model, notes=notes)
