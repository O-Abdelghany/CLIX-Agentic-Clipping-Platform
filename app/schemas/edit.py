"""Stage 5 formats: the edit plan of one clip, and the model's title answer.

Two clocks appear here:
- episode time: seconds on the one CLIX clock (Stage 1 times);
- video time: seconds in the source video file = episode time + video_offset
  (Stage 0 may keep only a test window of the video, e.g. from 60 s);
- out time: seconds in the finished short video (cold open first, then the main part).
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class _M(BaseModel):
    model_config = ConfigDict(extra="ignore")


class TitleAnswer(_M):
    """A short title for the clip, in the clip's main language, or null when none fits."""
    title: str | None = None
    reason: str | None = None


class Piece(_M):
    """One part of the source that plays in the short video, in play order."""
    kind: Literal["cold_open", "main"]
    episode_start: float
    episode_end: float
    video_start: float
    video_end: float
    out_start: float
    out_end: float


class Cue(_M):
    """One caption on screen: a few words, on the out clock."""
    start: float
    end: float
    text: str  # the words exactly as Stage 1 wrote them
    direction: Literal["rtl", "ltr"]  # rtl when most letters are Arabic


class EditPlan(_M):
    clip_id: str
    episode_id: str
    architecture: str  # "scorer" (architecture 1) or "direct" (architecture 2)
    video: str | None  # the source video (file path or URL) from stage0/source.json; None = unknown
    video_offset: float  # video time = episode time + video_offset
    layout: str  # how the picture becomes 9:16, see app.config.EDIT_LAYOUT
    duration: float  # seconds of the finished video
    pieces: list[Piece]
    captions: list[Cue]
    title: str | None = None
    title_model: str | None = None
    notes: list[str] = []  # things the render step or a person should know
