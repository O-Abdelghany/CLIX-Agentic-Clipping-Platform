"""Stage 3 checker: inspect each finished clip, send failures back to the builder, drop duplicates.

Team plan (docs/CLIX_TEAM_CONTEXT.md, Stage 3 design, "Checker"):
- It sees ONLY the finished clip: the clip's own sentences (cold open first), not the builder's
  reasons, not the scorer window, not the rest of the episode.
- It uses a different prompt (a viewer, not an editor) and can use a different model
  (CLIX_CHECKER_GEMINI_MODEL / CLIX_CHECKER_OLLAMA_MODEL, see app/llm.py).
- Part 1, code: length 30 s - 3 min, starts and ends on full sentences, no cut-off question,
  the payoff is not in the first part of the clip.
- Part 2, model: four yes/no questions (topic clear early, makes sense alone, ends on a payoff,
  opening line has one reading).
- A failed clip goes back to the builder with the reasons; at most MAX_REPAIR_ROUNDS repairs,
  then it is dropped. Accepted clips that cover the same moment are reduced to one.
"""

from app.builder.build import (QUESTION_MARKS, BoundsPicker, BuildRequest, ColdOpenPicker,
                               build_clip, format_lines)
from app.checker import prompts
from app.config import (CHECKER_DUPLICATE_OVERLAP, CHECKER_MAX_REPAIR_ROUNDS,
                        CHECKER_PAYOFF_EARLIEST, CLIP_MAX_SECONDS, CLIP_MIN_SECONDS)
from app.llm import LLMError, LLMRateLimitError, last_model
from app.schemas.builder import BuiltClip
from app.schemas.checker import CheckAnswer, CheckResult, ClipReport, Round
from app.schemas.stage1 import Sentence

MEANING_QUESTIONS = {
    "topic_clear_early": "after the first sentence a stranger does not know what this is about",
    "makes_sense_alone": "it does not make sense without the rest of the episode",
    "ends_on_payoff": "it does not end on a payoff",
    "hook_one_reading": "the opening line is unclear or can be read two ways",
}


def clip_sentences(clip: BuiltClip, sentences: list[Sentence]) -> list[Sentence]:
    """What the viewer sees, in play order: the cold open (if any), then the main part."""
    index = {s.sentence_id: i for i, s in enumerate(sentences)}
    main = sentences[index[clip.start_id]:index[clip.end_id] + 1]
    if clip.cold_open is not None:
        return [sentences[index[clip.cold_open.sentence_id]]] + main
    return main


# ---------------- Part 1: code ----------------

def code_checks(clip: BuiltClip, sentences: list[Sentence],
                payoff_id: str | None = None) -> list[str]:
    """Measurable rules. Empty list = pass."""
    problems = []
    index = {s.sentence_id: i for i, s in enumerate(sentences)}
    for sid in (clip.start_id, clip.end_id):
        if sid not in index:
            return [f"{sid} is not a sentence of the episode"]
    first, last = sentences[index[clip.start_id]], sentences[index[clip.end_id]]
    if clip.duration < CLIP_MIN_SECONDS:
        problems.append(f"too short: {clip.duration:.1f} s (minimum {CLIP_MIN_SECONDS:.0f} s)")
    if clip.duration > CLIP_MAX_SECONDS:
        problems.append(f"too long: {clip.duration:.1f} s (maximum {CLIP_MAX_SECONDS:.0f} s)")
    # Full sentences: the cut points must fall inside the first and last sentence's own time,
    # so no word of the sentence before or after is heard.
    if not first.start - 0.01 <= clip.start <= first.end:
        problems.append(f"start {clip.start:.2f} s is not inside its first sentence {first.sentence_id}")
    if not last.start <= clip.end <= last.end + 0.01:
        problems.append(f"end {clip.end:.2f} s is not inside its last sentence {last.sentence_id}")
    if last.text.strip().endswith(QUESTION_MARKS):
        problems.append(f"ends on a question ({last.sentence_id}); its answer is cut off")
    if payoff_id is not None and payoff_id in index:
        p = sentences[index[payoff_id]]
        main_length = clip.end - clip.start
        if main_length > 0 and clip.start <= p.start < clip.end:
            where = (p.start - clip.start) / main_length
            if where < CHECKER_PAYOFF_EARLIEST:
                problems.append(f"the payoff ({payoff_id}) comes in the first "
                                f"{CHECKER_PAYOFF_EARLIEST:.0%} of the clip; the rest comes after the point")
    return problems


# ---------------- Part 2: model ----------------

def check_clip(clip: BuiltClip, sentences: list[Sentence], ask) -> CheckResult:
    """Code checks + the model's yes/no checks. Raises LLMRateLimitError; other model errors
    become a failed check (so the clip is not accepted without being read)."""
    shown = clip_sentences(clip, sentences)
    prompt = prompts.CHECK.format(lines=format_lines(shown),
                                  cold_note=prompts.COLD_NOTE if clip.cold_open else "")
    try:
        answer = ask(prompt, CheckAnswer, system=prompts.SYSTEM)
    except LLMRateLimitError:
        raise
    except LLMError as exc:
        problems = code_checks(clip, sentences)
        return CheckResult(passed=False, code_problems=problems,
                           meaning_problems=[f"meaning check could not run: {exc}"])
    meaning = []
    for field, text in MEANING_QUESTIONS.items():
        verdict = getattr(answer, field)
        if not verdict.ok:
            meaning.append(f"{text}" + (f": {verdict.reason}" if verdict.reason else ""))
    code = code_checks(clip, sentences, answer.payoff_id)
    return CheckResult(passed=not code and not meaning, code_problems=code,
                       meaning_problems=meaning, fix=answer.fix, answer=answer,
                       model=last_model())


def feedback_for(clip: BuiltClip, result: CheckResult) -> str:
    """What goes back to the builder: the clip it made, what failed, and the suggested fix."""
    cold = f", cold open {clip.cold_open.sentence_id}" if clip.cold_open else ""
    lines = [f"Previous clip: {clip.start_id} to {clip.end_id}{cold} ({clip.duration:.0f} s)."]
    lines += [f"- {p}" for p in result.code_problems + result.meaning_problems]
    if result.fix:
        lines.append(f"Suggested fix: {result.fix}")
    return "\n".join(lines)


# ---------------- build, check, repair ----------------

def build_and_check(request: BuildRequest, sentences: list[Sentence], picker: BoundsPicker,
                    cold_picker: ColdOpenPicker | None, check_ask, clip_id: str,
                    max_repairs: int = CHECKER_MAX_REPAIR_ROUNDS,
                    first_clip: BuiltClip | None = None, rank: int | None = None) -> ClipReport:
    """Build a clip, check it, and repair it up to `max_repairs` times. Never raises on a model
    problem except LLMRateLimitError (the caller stops the run).

    `first_clip`: a clip made elsewhere (architecture 2 finds clips directly); it is checked as
    round 1, and repairs go through `picker` with the checker's reasons, as in architecture 1."""
    c = request.candidate
    report = ClipReport(window_start=c.start, window_end=c.end, window_score=c.score,
                        outcome="no clip", rank=rank)
    feedback = None
    for round_no in range(1, max_repairs + 2):
        if round_no == 1 and first_clip is not None:
            clip, why = first_clip, None
        else:
            clip, why = build_clip(request, picker, cold_picker, clip_id=clip_id,
                                   feedback=feedback)
        if clip is None:
            report.outcome = "no clip" if round_no == 1 else "dropped"
            report.reason = why if round_no == 1 else f"repair round {round_no - 1}: {why}"
            return report
        result = check_clip(clip, sentences, check_ask)
        report.rounds.append(Round(round=round_no, clip=clip, check=result))
        if result.passed:
            report.outcome, report.reason = "accepted", None
            return report
        feedback = feedback_for(clip, result)
    report.outcome = "dropped"
    report.reason = f"still failing after {max_repairs} repair rounds"
    return report


def overlap_share(a: BuiltClip, b: BuiltClip) -> float:
    """How much of the shorter main part the two clips share (0..1)."""
    shared = max(0.0, min(a.end, b.end) - max(a.start, b.start))
    shorter = min(a.end - a.start, b.end - b.start)
    return shared / shorter if shorter > 0 else 0.0


def remove_duplicates(reports: list[ClipReport],
                      limit: float = CHECKER_DUPLICATE_OVERLAP) -> list[ClipReport]:
    """Among accepted clips, keep the preferred one when two share more than `limit` of the
    shorter clip: the higher window score, or (no scores) the lower rank, then the earlier report.
    The others become outcome "duplicate". Changes the reports."""
    def preference(item):
        n, r = item
        return (-(r.window_score if r.window_score is not None else float("-inf")),
                r.rank if r.rank is not None else n, n)

    kept: list[ClipReport] = []
    for _, r in sorted(((n, r) for n, r in enumerate(reports) if r.outcome == "accepted"),
                       key=preference):
        clip = r.rounds[-1].clip
        twin = next((k for k in kept if overlap_share(clip, k.rounds[-1].clip) > limit), None)
        if twin is None:
            kept.append(r)
        else:
            r.outcome = "duplicate"
            r.reason = f"same moment as {twin.rounds[-1].clip.clip_id}, which is preferred"
    return reports
