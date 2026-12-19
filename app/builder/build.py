"""Stage 3 builder: turn one top scorer window into one clip.

Team plan (docs/CLIX_TEAM_CONTEXT.md, Stage 3 design, "Builder"):
  Input   one scorer window (start, end, score) + the Stage 1 sentences from
          BUILDER_CONTEXT_SECONDS before it to BUILDER_CONTEXT_SECONDS after it.
  Step 1  a BoundsPicker returns the start and end sentence IDs together (one model call).
  Step 2  optional: a ColdOpenPicker returns one stronger first line, or None (one model call).
  Step 3  code: trim filler sentences and silence at the edges, then the hard-rule checks
          (IDs exist and are in range, 30 s - 3 min, no cut-off question).
  Output  a BuiltClip record.

Swappable: Step 1 is any object with `name` and `pick(request) -> Bounds | None`.
LLMBoundsPicker is the first one. A trained start/end model can replace it later
without changing anything else in this file.

Stage 2 is not used here (first version, see the plan).
"""

from dataclasses import dataclass, field
from typing import Callable, Protocol

from app.config import (BUILDER_CONTEXT_SECONDS, BUILDER_SHOW_PAUSE_SECONDS, CLIP_MAX_SECONDS, CLIP_MIN_SECONDS,
                        COLD_OPEN_MAX_SECONDS, EDGE_PAD_SECONDS)
from app.llm import LLMError, LLMRateLimitError, call_model, last_model
from app.schemas.builder import (BoundsAnswer, BuiltClip, ColdOpen, ColdOpenAnswer,
                                 SourceWindow)
from app.schemas.stage1 import Event, Sentence
from app.builder import prompts
from app.stage2.lines import event_marker
from app.text import normalize

QUESTION_MARKS = ("?", "؟")

# A sentence made only of these words (after normalize) is filler and is trimmed from the edges.
# First guesses; extend when real clips show more.
FILLER_WORDS = {
    "um", "umm", "uh", "uhh", "hmm", "mm", "ah", "eh", "ok", "okay", "so", "well", "yeah", "like",
    "يعني", "اه", "آه", "ااه", "ايوه", "ايوا", "طيب", "ماشي", "اممم", "ممم", "ام", "يا", "ف", "فا", "بص",
}

Ask = Callable  # same signature as app.llm.call_model(prompt, schema, system=...)


# ---------------- input ----------------

@dataclass
class Candidate:
    """One top window from the scorer (or, for repairs in architecture 2, a found clip's span)."""
    episode_id: str
    start: float
    end: float
    score: float | None
    scorer: str | None = None


@dataclass
class BuildRequest:
    """What a BoundsPicker sees: the candidate and the sentences around it, in order."""
    candidate: Candidate
    sentences: list[Sentence]
    events: list[Event] = field(default_factory=list)

    def index(self) -> dict[str, int]:
        return {s.sentence_id: i for i, s in enumerate(self.sentences)}


def make_request(sentences: list[Sentence], events: list[Event], candidate: Candidate,
                 context_seconds: float = BUILDER_CONTEXT_SECONDS) -> BuildRequest:
    """Sentences that overlap [window start - context, window end + context]."""
    lo, hi = candidate.start - context_seconds, candidate.end + context_seconds
    near = [s for s in sentences if s.end > lo and s.start < hi]
    near_events = [e for e in events if e.end > lo and e.start < hi]
    return BuildRequest(candidate=candidate, sentences=near, events=near_events)


def _clock(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def format_lines(sentences: list[Sentence], events: list[Event] = (),
                 window: tuple[float, float] | None = None) -> str:
    """One line per sentence: [">> "]ID|SPEAKER|mm:ss|text  [events].

    mm:ss counts from the first sentence shown, so the model can judge clip length.
    ">>" marks sentences whose middle lies inside `window` (the part the scorer liked).
    Each event is attached to the last sentence that starts at or before it. Short pauses
    (silence/music under BUILDER_SHOW_PAUSE_SECONDS) are left out: real Stage 1 output has
    dozens of them, and they only add noise for the model.
    """
    if not sentences:
        return ""
    t0 = sentences[0].start
    markers: dict[int, list[str]] = {}
    shown = [e for e in events if e.type not in ("silence", "music")
             or e.end - e.start >= BUILDER_SHOW_PAUSE_SECONDS]
    for e in sorted(shown, key=lambda e: e.start):
        i = max(0, sum(1 for s in sentences if s.start <= e.start) - 1)
        markers.setdefault(i, []).append(event_marker(e))
    lines = []
    for i, s in enumerate(sentences):
        text = " ".join(s.text.splitlines())
        line = f"{s.sentence_id}|{s.speaker_id}|{_clock(s.start - t0)}|{text}"
        if markers.get(i):
            line += "  " + " ".join(markers[i])
        if window is not None:
            inside = window[0] <= (s.start + s.end) / 2 < window[1]
            line = (">> " if inside else "   ") + line
        lines.append(line)
    return "\n".join(lines)


# ---------------- Step 1: pick start and end (swappable) ----------------

@dataclass
class Bounds:
    start_id: str
    end_id: str
    reason: str | None = None


class BoundsPicker(Protocol):
    name: str

    def pick(self, request: BuildRequest, feedback: str | None = None) -> Bounds | None:
        """Start and end sentence IDs of the best clip in request.sentences, or None.
        `feedback` is the checker's reason why the previous try failed (a picker may ignore it)."""


def bounds_problem(request: BuildRequest, start_id: str | None, end_id: str | None) -> str | None:
    """Why these IDs cannot be used, or None when they can."""
    index = request.index()
    if not start_id or not end_id:
        return "only one of start_id / end_id was given"
    for sid in (start_id, end_id):
        if sid not in index:
            return f"{sid} is not one of the sentence IDs shown"
    if index[start_id] > index[end_id]:
        return f"start {start_id} comes after end {end_id}"
    return None


class LLMBoundsPicker:
    """Step 1 with a language model: one call returns both IDs. One extra call if an ID is bad."""
    name = "llm"

    def __init__(self, ask: Ask = call_model):
        self.ask = ask

    def pick(self, request: BuildRequest, feedback: str | None = None) -> Bounds | None:
        c = request.candidate
        lines = format_lines(request.sentences, request.events, (c.start, c.end))
        note = prompts.REPAIR.format(feedback=feedback) if feedback else ""
        prompt = prompts.BOUNDS.format(lines=lines, min_s=CLIP_MIN_SECONDS, max_s=CLIP_MAX_SECONDS,
                                       feedback=note)
        answer = self.ask(prompt, BoundsAnswer, system=prompts.SYSTEM)
        if answer.start_id is None and answer.end_id is None:
            return None
        problem = bounds_problem(request, answer.start_id, answer.end_id)
        if problem:
            fix = prompts.BOUNDS.format(lines=lines, min_s=CLIP_MIN_SECONDS,
                                        max_s=CLIP_MAX_SECONDS,
                                        feedback=note + prompts.BOUNDS_FIX.format(problem=problem))
            answer = self.ask(fix, BoundsAnswer, system=prompts.SYSTEM)
            if answer.start_id is None and answer.end_id is None:
                return None
        # Still-bad IDs are returned as they are; build_clip reports them.
        return Bounds(start_id=answer.start_id or "", end_id=answer.end_id or "",
                      reason=answer.reason)


# ---------------- Step 2: optional cold open ----------------

class ColdOpenPicker(Protocol):
    def pick(self, clip_sentences: list[Sentence]) -> str | None:
        """A sentence ID from clip_sentences to play first, or None."""


class LLMColdOpenPicker:
    def __init__(self, ask: Ask = call_model):
        self.ask = ask

    def pick(self, clip_sentences: list[Sentence]) -> str | None:
        prompt = prompts.COLD_OPEN.format(lines=format_lines(clip_sentences))
        return self.ask(prompt, ColdOpenAnswer, system=prompts.SYSTEM).sentence_id


# ---------------- Step 3: code trims and checks ----------------

def is_filler(s: Sentence) -> bool:
    """True when the sentence is empty or made only of filler words."""
    return all(w in FILLER_WORDS for w in normalize(s.text).split())


def trim_edges(clip: list[Sentence], pad: float = EDGE_PAD_SECONDS):
    """Drop filler-only sentences at both edges (never the last one left), then move the start to
    just before the first timed word and the end to just after the last timed word.
    Returns (kept sentences, start, end, notes)."""
    notes = []
    first, last = 0, len(clip) - 1
    while first < last and is_filler(clip[first]):
        notes.append(f"dropped filler sentence {clip[first].sentence_id} at the start")
        first += 1
    while last > first and is_filler(clip[last]):
        notes.append(f"dropped filler sentence {clip[last].sentence_id} at the end")
        last -= 1
    kept = clip[first:last + 1]
    start, end = kept[0].start, kept[-1].end
    timed_first = [w.start for w in kept[0].words if w.start is not None]
    timed_last = [w.end for w in kept[-1].words if w.end is not None]
    if timed_first:
        new = max(start, min(timed_first) - pad)
        if new - start > 0.05:
            notes.append(f"start moved from {start:.2f} to {new:.2f} s (silence before the first word)")
        start = new
    if timed_last:
        new = min(end, max(timed_last) + pad)
        if end - new > 0.05:
            notes.append(f"end moved from {end:.2f} to {new:.2f} s (silence after the last word)")
        end = new
    return kept, round(start, 3), round(end, 3), notes


def check_rules(kept: list[Sentence], duration: float) -> list[str]:
    """Hard rules measured by code. Empty list = pass. (Full sentences and IDs in range are
    already true here: the clip is a range of sentence IDs that build_clip checked.)"""
    problems = []
    if duration < CLIP_MIN_SECONDS:
        problems.append(f"too short: {duration:.1f} s (minimum {CLIP_MIN_SECONDS:.0f} s)")
    if duration > CLIP_MAX_SECONDS:
        problems.append(f"too long: {duration:.1f} s (maximum {CLIP_MAX_SECONDS:.0f} s)")
    if kept[-1].text.strip().endswith(QUESTION_MARKS):
        problems.append(f"ends on a question ({kept[-1].sentence_id}); its answer is cut off")
    return problems


# ---------------- the whole builder for one candidate ----------------

def build_clip(request: BuildRequest, picker: BoundsPicker,
               cold_picker: ColdOpenPicker | None = None, clip_id: str = "CLIP01",
               feedback: str | None = None):
    """Returns (BuiltClip, None), or (None, reason) when no clip can be made.

    A clip that breaks a hard rule is still returned, with status "fail" and its problems,
    so the checker can try to repair it later. LLMRateLimitError is raised (the caller stops).
    """
    c = request.candidate
    if not request.sentences:
        return None, "no sentences near this window"
    try:
        bounds = picker.pick(request, feedback) if feedback else picker.pick(request)
    except LLMRateLimitError:
        raise
    except LLMError as exc:
        return None, f"model call failed: {exc}"
    model = last_model() if picker.name == "llm" else None
    if bounds is None:
        return None, "the picker found no good clip near this window"
    problem = bounds_problem(request, bounds.start_id, bounds.end_id)
    if problem:
        return None, f"unusable bounds: {problem}"

    index = request.index()
    clip = request.sentences[index[bounds.start_id]:index[bounds.end_id] + 1]
    return finish_clip(clip, clip_id=clip_id, episode_id=c.episode_id,
                       source=SourceWindow(start=c.start, end=c.end, score=c.score, scorer=c.scorer),
                       reason=bounds.reason, picked_by=picker.name, model=model,
                       cold_picker=cold_picker), None


def apply_cold_open(kept: list[Sentence], duration: float, cold_id: str | None):
    """Code rules for a cold open. Returns (ColdOpen or None, new duration, notes).
    A bad cold open is dropped with a note; it never fails the clip."""
    if cold_id is None:
        return None, duration, []
    s = {x.sentence_id: x for x in kept}.get(cold_id)
    if s is None:
        why = "not a sentence of the clip"
    elif s.sentence_id == kept[0].sentence_id:
        why = "it is already the first sentence"
    elif s.end - s.start > COLD_OPEN_MAX_SECONDS:
        why = f"longer than {COLD_OPEN_MAX_SECONDS:.0f} s"
    elif duration + (s.end - s.start) > CLIP_MAX_SECONDS:
        why = f"the clip would pass {CLIP_MAX_SECONDS:.0f} s"
    else:
        return (ColdOpen(sentence_id=s.sentence_id, start=s.start, end=s.end),
                duration + (s.end - s.start), [])
    return None, duration, [f"cold open {cold_id} ignored: {why}"]


def finish_clip(clip: list[Sentence], *, clip_id: str, episode_id: str, source: SourceWindow,
                reason: str | None, picked_by: str, model: str | None,
                cold_picker: ColdOpenPicker | None = None, cold_id: str | None = None) -> BuiltClip:
    """Step 3 for any picker: trim the edges, add the cold open (from cold_picker, or an ID
    the picker already gave), run the hard-rule checks, and make the record."""
    kept, start, end, trims = trim_edges(clip)
    duration = end - start
    notes: list[str] = []
    if cold_picker is not None and cold_id is None and len(kept) > 1:
        try:
            cold_id = cold_picker.pick(kept)
        except LLMRateLimitError:
            raise
        except LLMError as exc:
            notes.append(f"cold open skipped: model call failed: {exc}")
    cold, duration, cold_notes = apply_cold_open(kept, duration, cold_id)
    notes += cold_notes
    problems = check_rules(kept, duration)
    return BuiltClip(
        clip_id=clip_id, episode_id=episode_id,
        start_id=kept[0].sentence_id, end_id=kept[-1].sentence_id, start=start, end=end,
        duration=round(duration, 3), cold_open=cold, source_window=source,
        reason=reason, trims=trims, problems=problems, notes=notes,
        picked_by=picked_by, model=model, status="fail" if problems else "pass")


# ---------------- choosing the top windows ----------------

def top_windows(candidates: list[Candidate], k: int) -> list[Candidate]:
    """The k best windows that do not overlap each other (best first).

    Neighbouring windows overlap (60 s every 15 s), so a strong moment shows up as several high
    windows; keeping only the best of each overlapping group gives one candidate per moment.
    """
    chosen: list[Candidate] = []
    for cand in sorted(candidates, key=lambda c: (-c.score, c.start)):
        if len(chosen) >= k:
            break
        if all(cand.end <= o.start or cand.start >= o.end for o in chosen):
            chosen.append(cand)
    return chosen
