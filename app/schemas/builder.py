"""Stage 3 builder formats: what the model answers, and the stored clip record.

Team plan (docs/CLIX_TEAM_CONTEXT.md, Stage 3 design, "Builder"):
one top window from the scorer -> one clip (start, end, optional cold open).
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class _M(BaseModel):
    model_config = ConfigDict(extra="ignore")


# ---------------- model answers ----------------

class BoundsAnswer(_M):
    """Step 1: the first and last sentence of the best clip, given together. Both null = no good clip."""
    start_id: str | None = None
    end_id: str | None = None
    reason: str | None = None


class ColdOpenAnswer(_M):
    """Step 2 (optional): one strong sentence to play before the clip, or null."""
    sentence_id: str | None = None
    reason: str | None = None


# ---------------- stored record ----------------

class SourceWindow(_M):
    """Where the clip came from: the scorer window (architecture 1) or the episode chunk the
    LLM read (architecture 2, "direct"; score is null there)."""
    start: float
    end: float
    score: float | None = None
    scorer: str | None = None  # e.g. "trained", "fewshot", "direct"; None when unknown


class ColdOpen(_M):
    sentence_id: str
    start: float
    end: float


class BuiltClip(_M):
    clip_id: str
    episode_id: str
    start_id: str
    end_id: str
    start: float  # seconds on the episode clock, after edge trims
    end: float
    duration: float  # seconds the viewer watches: main part + cold open
    cold_open: ColdOpen | None = None
    source_window: SourceWindow
    reason: str | None = None  # why the picker chose these bounds (from the model)
    trims: list[str] = []  # what the edge trims changed
    problems: list[str] = []  # hard-rule checks that failed; empty = pass
    notes: list[str] = []  # things that were ignored (e.g. a bad cold open), not failures
    picked_by: str  # which bounds picker made the clip: "llm" now, "trained" later
    model: str | None = None  # the model that answered, from app.llm.last_model()
    status: Literal["pass", "fail"]


# ---------------- architecture 2 ("direct") model answer ----------------

class FoundClip(_M):
    start_id: str
    end_id: str
    cold_open_id: str | None = None
    reason: str | None = None


class DirectAnswer(_M):
    """One call per big chunk: the best clips in it, best first. An empty list is allowed."""
    clips: list[FoundClip] = []
