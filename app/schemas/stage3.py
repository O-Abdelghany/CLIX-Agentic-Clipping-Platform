"""Stage 3 formats: what the scoring model returns, and the stored clip record."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

ScoreValue = Annotated[int, Field(ge=1, le=5)]
CORE = ("hook", "self_contained", "value", "complete")
BOOSTERS = ("energy", "reactions")


class _M(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Score(_M):
    score: ScoreValue
    evidence: str  # a sentence ID, a time, or a short quote


class ScoringOutput(_M):
    """One model call per candidate clip."""
    hook: Score  # the clip's natural first sentence(s), heard cold
    self_contained: Score
    value: Score
    complete: Score
    energy: Score
    reactions: Score
    cold_open_id: str | None = None  # a hook candidate to play first, only if the opening is weak
    cold_open_hook: Score | None = None  # the hook score if that cold open is used
    title: str
    notes_for_stage4: str | None = None
    new_start_id: str | None = None  # only when revising after feedback
    new_end_id: str | None = None


class Piece(_M):
    role: Literal["cold_open", "main"]
    start_id: str
    end_id: str
    start: float
    end: float


class Edit(_M):
    type: Literal["trim_silence", "trim_music"]
    start: float  # the time range that is cut out
    end: float
    event_id: str | None = None


class Clip(_M):
    clip_id: str
    episode_id: str
    moment_id: str
    segment_id: str
    moment_type: str
    pieces: list[Piece]  # in play order
    title: str
    edits: list[Edit] = []
    scores: dict[str, Score]
    core_pass: bool
    total: int
    duration: float  # seconds after edits, cold open included
    flags: list[str] = []  # e.g. context too far back to include
    notes_for_stage4: str | None = None
    round: int = 1
    model: str | None = None  # the model that scored the clip and wrote the title
    status: Literal["pass", "fail"]
