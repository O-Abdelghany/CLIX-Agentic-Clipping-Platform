"""Pydantic models for the five Stage 1 files.

These models only check types and required fields. The rules from the
Stage 1 checklist (time ranges, unique IDs, confidence range, ...) live in
app/stage2/checks.py, so each problem is reported under its checklist number.

See MDs/CLIX What Stage 1 must deliver.md for the format.
"""

from pydantic import BaseModel, ConfigDict

# Allowed values. Kept here so they are easy to change once the Stage 1 team confirms them.
LANGUAGES = ("ar", "en", "mixed")
EVENT_TYPES = ("laughter", "silence", "music")


class _Record(BaseModel):
    # Ignore extra fields so Stage 1 can add data without breaking Stage 2.
    model_config = ConfigDict(extra="ignore")


class Episode(_Record):
    episode_id: str
    duration: float
    tools: dict[str, str] = {}
    chunk_edges: list[float] = []


class Word(_Record):
    text: str
    start: float | None  # None when the aligner gave the word no timing
    end: float | None
    confidence: float | None


class Sentence(_Record):
    sentence_id: str
    speaker_id: str
    start: float
    end: float
    text: str
    language: str | None  # None: no letters at all (e.g. "30%؟"); Stage 1 allows it
    confidence: float | None
    words: list[Word]


class Turn(_Record):
    turn_id: str
    speaker_id: str
    start: float
    end: float
    confidence: float | None


class VoicePoint(_Record):
    speaker_id: str
    start: float
    end: float
    # None when the tool could not measure it for that second (e.g. no voiced sound for pitch)
    loudness: float | None
    speaking_speed: float | None
    pitch_variation: float | None
    confidence: float | None


class VoiceFile(_Record):
    units: dict[str, str]
    speaker_averages: dict[str, dict[str, float | None]] = {}
    points: list[VoicePoint]


class Event(_Record):
    event_id: str
    type: str
    start: float
    end: float
    speaker_id: str | None
    confidence: float | None
