"""Stage 3: pick candidate moments, shape clip windows, score them, write titles.

Process (MDs/CLIX clip discovery plan and checkpoint.md, section 6):
1. Take candidate moments from Stage 2 (code pre-ranks them; the top
   STAGE3_MAX_CANDIDATES go to the model, to stay inside free-tier limits).
2. Shape the window (app/stage3/window.py): context, Q&A, ads, silence trims.
3. One model call scores the six criteria with evidence, writes the title and may pick
   a cold open. Code applies the rules: cold open only for weak openings and only with a
   hook candidate that makes sense alone and does not give away the answer; pass mark;
   total = core + energy + REACTIONS_WEIGHT x reactions.
4. Revision: with reviewer feedback the model may move the cut points (checked again by
   the window rules) and rewrite the title.
"""

from app.config import CORE_PASS_MARK, REACTIONS_WEIGHT
from app.llm import LLMError, LLMRateLimitError, last_model
from app.schemas.stage2 import StoredMoment
from app.schemas.stage3 import BOOSTERS, CORE, Clip, Piece, Score, ScoringOutput
from app.stage2.lines import CONTEXT_PREFIX, pass2_lines
from app.stage3 import prompts
from app.stage3.window import Stage3Context, Window, shape_window

MAX_ROUNDS = 3


def prescore(m: StoredMoment) -> float:
    """Code-only ranking from Stage 2 hints, to choose which moments the model scores."""
    usable_hook = any(h.makes_sense_alone and not h.gives_away_answer for h in m.hook_candidates)
    return (2 * m.complete + bool(m.parts.landing) + bool(m.parts.setup) + usable_hook
            + bool(m.value) + min(len(m.reactions), 3) + (m.energy.peak_percentile or 0) / 100
            + (m.confidence if m.confidence is not None else 0.5))


def select_candidates(details, limit: int) -> list[StoredMoment]:
    moments = [m for d in details if not d.ad for m in d.moments]
    moments.sort(key=lambda m: (-prescore(m), m.start))
    return moments[:limit]


def _eligible_hooks(moment: StoredMoment, ctx: Stage3Context, window: Window) -> list[str]:
    lo, hi = ctx.pos[window.start_id], ctx.pos[window.end_id]
    return [h.sentence_id for h in moment.hook_candidates
            if h.makes_sense_alone and not h.gives_away_answer and h.sentence_id in ctx.pos
            and lo <= ctx.pos[h.sentence_id] <= hi and h.sentence_id != window.start_id]


def _prompt(moment, ctx, segment, window, eligible, feedback, round_no) -> str:
    context = 5 if feedback else 0
    lines = pass2_lines(ctx.data, window.start_id, window.end_id, context)
    e = moment.energy
    reactions = "; ".join(
        f"{r.type} by {r.who or '?'} after {', '.join(r.trigger_ids) or '?'}"
        f" (strength {r.strength if r.strength is not None else 'unknown'})"
        for r in moment.reactions) or "none detected"
    hooks = "; ".join(f"{h.sentence_id} ({h.why}; makes sense alone: {h.makes_sense_alone}; "
                      f"gives away the answer: {h.gives_away_answer})"
                      for h in moment.hook_candidates) or "none"
    edits = ", ".join(f"{x.type} {x.start:.1f}-{x.end:.1f}s" for x in window.edits) or "none"
    return prompts.SCORE_CLIP.format(
        segment_title=segment.title, segment_summary=segment.summary, moment_type=moment.type,
        value=moment.value or "not stated", duration=window.duration, edits=edits,
        lines="\n".join(lines), hooks=hooks, flags="; ".join(window.flags) or "none",
        speaker=e.speaker_id or "the main speaker",
        energy_avg=e.average_percentile if e.average_percentile is not None else "unknown",
        energy_peak=e.peak_percentile if e.peak_percentile is not None else "unknown",
        reactions=reactions,
        feedback=prompts.FEEDBACK.format(round=round_no, feedback=feedback) if feedback else "",
        cold_open_options=", ".join(eligible) or "none (do not use a cold open)",
        bounds_rule=prompts.BOUNDS_RULE if feedback else "",
        bounds_fields=prompts.BOUNDS_FIELDS if feedback else "")


def build_clip(moment: StoredMoment, ctx: Stage3Context, segment, episode_id: str, ask,
               feedback: str | None = None, round_no: int = 1, clip_id: str = "CLIP??"):
    """Returns (Clip, None) or (None, reason)."""
    window = shape_window(moment, ctx)
    if isinstance(window, str):
        return None, window
    eligible = _eligible_hooks(moment, ctx, window)
    try:
        out = ask(_prompt(moment, ctx, segment, window, eligible, feedback, round_no),
                  ScoringOutput, system=prompts.SYSTEM)
        new_start = out.new_start_id if out.new_start_id in ctx.pos else window.start_id
        new_end = out.new_end_id if out.new_end_id in ctx.pos else window.end_id
        if feedback and (new_start, new_end) != (window.start_id, window.end_id):
            if ctx.pos[new_start] > ctx.pos[new_end]:
                return None, f"reviewer-driven cut points {new_start}..{new_end} are reversed"
            moved = moment.model_copy(update={"start_id": new_start, "end_id": new_end})
            window = shape_window(moved, ctx)
            if isinstance(window, str):
                return None, window
            eligible = _eligible_hooks(moment, ctx, window)
            out = ask(_prompt(moment, ctx, segment, window, eligible, None, round_no),
                      ScoringOutput, system=prompts.SYSTEM)
    except LLMRateLimitError:
        raise  # out of quota: the caller stops scoring
    except LLMError as exc:
        return None, f"model call failed: {exc}"

    flags = list(window.flags)
    scores = {name: getattr(out, name) for name in CORE + BOOSTERS}
    pieces = []
    duration = window.duration
    if out.cold_open_id:
        if out.cold_open_id not in eligible:
            flags.append(f"cold open {out.cold_open_id} ignored: not an eligible hook candidate")
        elif out.hook.score >= CORE_PASS_MARK:
            flags.append("cold open ignored: the natural opening is not weak")
        else:
            s = ctx.sentences[ctx.pos[out.cold_open_id]]
            pieces.append(Piece(role="cold_open", start_id=s.sentence_id, end_id=s.sentence_id,
                                start=s.start, end=s.end))
            duration += s.end - s.start
            if out.cold_open_hook:
                scores["hook"] = out.cold_open_hook
    pieces.append(Piece(role="main", start_id=window.start_id, end_id=window.end_id,
                        start=window.start, end=window.end))
    if window.start_id == window.end_id and scores["complete"].score >= CORE_PASS_MARK:
        # Rubric B4 needs a setup AND a landing; one sentence cannot hold both.
        scores["complete"] = Score(score=CORE_PASS_MARK - 1, evidence=(
            "code rule: the clip is a single sentence, so it cannot have both a setup and a landing"))
    core_pass = all(scores[name].score >= CORE_PASS_MARK for name in CORE)
    total = (sum(scores[name].score for name in CORE) + scores["energy"].score
             + REACTIONS_WEIGHT * scores["reactions"].score)
    return Clip(clip_id=clip_id, episode_id=episode_id, moment_id=moment.id,
                segment_id=moment.segment_id, moment_type=moment.type, pieces=pieces,
                title=out.title, edits=window.edits, scores=scores, core_pass=core_pass, total=total,
                duration=round(duration, 3), flags=flags, notes_for_stage4=out.notes_for_stage4,
                round=round_no, model=last_model(), status="pass" if core_pass else "fail"), None
