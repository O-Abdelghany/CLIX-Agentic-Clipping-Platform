"""Pydantic formats for what each Stage 2 model pass returns.

Fields follow the tables in MDs/CLIX Stage 2 Video understanding.md.
Rule "allow empty answers": any field whose true answer may be "none" is
nullable or an empty list, so the model is never forced to invent something.
These models check types and allowed values only. Code in app/stage2/validate.py
checks that every ID exists and that things are in order.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SEGMENT_KINDS = ("main", "tangent", "ad", "intro", "outro", "other")
MOMENT_TYPES = ("story", "joke", "advice", "opinion", "debate", "fact")
LINK_TYPES = ("refers_to", "answers", "continues", "sets_up")


# Confidence is 0 to 1, or None when not given.
Confidence = Annotated[float | None, Field(ge=0, le=1)]


class _Out(BaseModel):
    model_config = ConfigDict(extra="ignore")

    @model_validator(mode="before")
    @classmethod
    def _null_means_default(cls, data):
        """Models often write null for "nothing" (e.g. "links": null). For fields that have
        a non-null default (an empty list, empty parts), treat null as that default."""
        if isinstance(data, dict):
            data = {
                k: v for k, v in data.items()
                if not (v is None and k in cls.model_fields
                        and not cls.model_fields[k].is_required()
                        and cls.model_fields[k].get_default(call_default_factory=True) is not None)
            }
        return data


# ---------- Pass 1: skeleton ----------

class SkeletonSegment(_Out):
    start_id: str
    end_id: str
    title: str
    summary: str
    thread: str | None = None  # topic name; segments on the same topic share it
    kind: Literal["main", "tangent", "ad", "intro", "outro", "other"]
    unfinished: bool = False  # window mode only: may continue past the window


class Entity(_Out):
    name: str
    first_mention_id: str
    intro: str


class Pass1Output(_Out):
    segments: list[SkeletonSegment]
    entities: list[Entity] = []
    episode_summary: str | None = None


# ---------- Pass 2: detail (one worker per segment) ----------

class Span(_Out):
    start_id: str
    end_id: str


class Parts(_Out):
    setup: Span | None = None
    point: Span | None = None
    landing: Span | None = None


class Question(_Out):
    question_id: str
    answer_start_id: str | None = None  # None when the answer is not in this segment
    answer_end_id: str | None = None


class Hook(_Out):
    sentence_id: str
    why: str
    makes_sense_alone: bool
    gives_away_answer: bool


class NeedsContext(_Out):
    phrase: str
    sentence_id: str
    points_to: str | None = None  # None when unknown; Pass 3 may fill it


class Reaction(_Out):
    type: str  # e.g. laughter, challenge
    who: str | None = None
    sentence_id: str | None = None
    event_id: str | None = None
    trigger_ids: list[str] = []


class Moment(_Out):
    type: Literal["story", "joke", "advice", "opinion", "debate", "fact"]
    start_id: str
    end_id: str
    confidence: Confidence = None
    parts: Parts = Parts()
    complete: bool
    cut_at_start: bool = False
    cut_at_end: bool = False
    hook_candidates: list[Hook] = []
    value: str | None = None
    needs_context: list[NeedsContext] = []
    reactions: list[Reaction] = []


class UnresolvedReference(_Out):
    ref_id: str
    phrase: str
    sentence_id: str


class Pass2Output(_Out):
    ad: bool
    questions: list[Question] = []
    moments: list[Moment] = []
    unresolved_references: list[UnresolvedReference] = []


# ---------- Pass 3: links ----------

class Link(_Out):
    type: Literal["refers_to", "answers", "continues", "sets_up"]
    # A link joins two sentences (preferred) or two segments.
    source_id: str | None = None
    target_id: str | None = None
    source_segment: str | None = None
    target_segment: str | None = None
    ref_id: str | None = None
    confidence: Confidence = None


class Pass3Output(_Out):
    links: list[Link] = []


# ---------- Pass 1 merge step (window mode) ----------

class Alias(_Out):
    alias: str
    canonical: str


class MergeOutput(_Out):
    """The merge step never rewrites segments; it only says what to join (code applies it)."""
    merge_with_next: list[int] = []  # 1-based segment numbers to join with the next one
    thread_aliases: list[Alias] = []  # "the delivery app" -> "Tawseel"
    entity_aliases: list[Alias] = []  # "my brother" -> "Ahmed"
    episode_summary: str | None = None


# ---------- What Stage 2 stores (written by code, read by Stage 3) ----------

class Segment(_Out):
    id: str  # SEG01
    start_id: str
    end_id: str
    start: float
    end: float
    title: str
    summary: str
    thread: str | None = None
    kind: Literal["main", "tangent", "ad", "intro", "outro", "other"]
    model: str | None = None  # which model produced it, e.g. "ollama/gemma4:e4b"


class Skeleton(_Out):
    episode_id: str
    episode_summary: str | None = None
    segments: list[Segment] = []


class Energy(_Out):
    speaker_id: str | None = None
    average_percentile: float | None = None  # 0-100 vs the speaker's own voice points
    peak_percentile: float | None = None
    peak_time: float | None = None


class StoredReaction(Reaction):
    start: float | None = None
    end: float | None = None
    strength: float | None = None  # 0-100 percentile vs the speaker's usual reactions; None if too little data


class StoredMoment(Moment):
    id: str  # SEG11-M01
    segment_id: str
    start: float
    end: float
    energy: Energy = Energy()
    reactions: list[StoredReaction] = []
    repaired: bool = False  # True when edge repair joined two halves
    model: str | None = None  # which model produced it, e.g. "ollama/gemma4:e4b"


class SegmentDetail(_Out):
    segment_id: str
    ad: bool
    model: str | None = None  # which model produced it, e.g. "ollama/gemma4:e4b"
    questions: list[Question] = []
    moments: list[StoredMoment] = []
    unresolved_references: list[UnresolvedReference] = []


class IndexEntry(_Out):
    id: str
    start: float
    end: float
    title: str
    thread: str | None = None
    kind: str
    ad: bool = False
    moments: list[str] = []
    file: str


class StageError(_Out):
    step: str  # e.g. "pass1 window 2", "pass2 SEG04"
    message: str
