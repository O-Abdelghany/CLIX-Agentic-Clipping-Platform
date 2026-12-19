"""Stage 3 checker formats: the model's yes/no answers and the stored check result."""

from pydantic import BaseModel, ConfigDict

from app.schemas.builder import BuiltClip


class _M(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Verdict(_M):
    ok: bool  # True = this check passes
    reason: str | None = None  # short; required in the prompt when ok is false


class CheckAnswer(_M):
    """The meaning checks. The checker sees ONLY the finished clip."""
    topic_clear_early: Verdict  # after the first sentence, does a stranger know what this is about?
    makes_sense_alone: Verdict  # does it make sense without the rest of the episode?
    ends_on_payoff: Verdict  # does it end on a payoff (a laugh, an answer, a conclusion)?
    hook_one_reading: Verdict  # is the opening line clear, with only one reading?
    payoff_id: str | None = None  # the sentence where the payoff lands, if any
    fix: str | None = None  # one concrete change that would fix the clip, if it fails


class CheckResult(_M):
    passed: bool
    code_problems: list[str] = []
    meaning_problems: list[str] = []
    fix: str | None = None
    answer: CheckAnswer | None = None  # None when the model call failed or was not needed
    model: str | None = None


class Round(_M):
    """One build + check. Round 1 is the first build; rounds 2-3 are repairs."""
    round: int
    clip: BuiltClip
    check: CheckResult


class ClipReport(_M):
    """Everything that happened to one scorer window."""
    window_start: float
    window_end: float
    window_score: float | None = None  # null for architecture 2 (no scorer)
    rank: int | None = None  # order of preference when no score exists (lower = better)
    rounds: list[Round] = []
    outcome: str  # "accepted", "dropped", "duplicate", "no clip"
    reason: str | None = None
