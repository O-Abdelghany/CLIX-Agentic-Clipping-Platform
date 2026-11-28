# Stage 2 steps 2–3: text lines and pass formats (design)

Approved by ammar on 2026-11-28 ("continue executing").

## Why
The LLM passes need (a) compact text to read and (b) strict formats for what they return, with code checking every ID. Model choice is still open, so nothing here calls a model.

## Approaches
- Chosen: plain functions over the step 1 `Stage1Data`; Pydantic models for pass outputs; separate plain-code validators that return a `CheckReport`-style list of problems (same pattern as step 1).
- Rejected: Pydantic validators that look up sentence IDs (needs the transcript inside the model; harder to test, first error stops).
- Rejected: a real tokenizer library now (depends on the unchosen model).

## Step 2: `app/stage2/lines.py`
- `short_line(s) -> "S0411|SPK1|text"`; newlines in text become spaces; text otherwise unchanged.
- `pass1_text(data) -> str`: all short lines joined by "\n".
- `event_marker(e) -> "[E0103 laughter: SPK1]"`, `"[E0102 silence 3.4s]"` (silence and music show length; speaker shown when known).
- `pass2_lines(data, start_id, end_id, context=3) -> list[str]`: sentences in range with markers appended to the last sentence that starts at or before the event start (events before the first sentence go on the first sentence); `context` sentences before and after, prefixed `(context) `. Markers are added to context lines too.
- `estimate_tokens(text) -> int`: rough, `ceil(len(text) / 3)`; labeled as an estimate everywhere. `count_tokens` parameter lets a real tokenizer be passed in later.
- Command: `python -m app.stage2.lines <episode>` prints sentence count, characters and estimated Pass 1 tokens (refuses when step 1 checks have errors).

## Step 3: `app/schemas/stage2.py` and `app/stage2/validate.py`
Models (all `extra="ignore"`; nullable/empty-list where "none" is a true answer):
- Pass 1: `SkeletonSegment(start_id, end_id, title, summary, thread: str|None, kind: main|tangent|ad|intro|outro|other, unfinished=False)`, `Entity(name, first_mention_id, intro)`, `Pass1Output(segments, entities=[], episode_summary: str|None)`.
- Pass 2: `Span(start_id, end_id)`, `Parts(setup, point, landing: Span|None)`, `Question(question_id, answer_start_id|None, answer_end_id|None)`, `Hook(sentence_id, why, makes_sense_alone, gives_away_answer)`, `NeedsContext(phrase, sentence_id, points_to|None)`, `Reaction(type, who|None, sentence_id|None, event_id|None, trigger_ids=[])`, `Moment(type: story|joke|advice|opinion|debate|fact, start_id, end_id, confidence|None, parts, complete, cut_at_start=False, cut_at_end=False, hook_candidates=[], value|None, needs_context=[], reactions=[])`, `UnresolvedReference(ref_id, phrase, sentence_id)`, `Pass2Output(ad, questions=[], moments=[], unresolved_references=[])`.
- Pass 3: `Link(type: refers_to|answers|continues|sets_up, source_id|None, target_id|None, source_segment|None, target_segment|None, ref_id|None, confidence|None)`, `Pass3Output(links=[])`.
Validators return a list of `Problem` (reuse `app.stage2.report`; `check` = 0, item_id = the bad ID):
- `validate_pass1(out, sentence_ids)`: IDs exist; each segment start ≤ end; segments in order, cover every sentence, no gaps/overlaps; entity first mentions exist.
- `validate_pass2(out, sentence_ids, event_ids, segment_ids_range)`: all sentence/event IDs exist; moment start ≤ end; parts inside the moment and in order setup ≤ point ≤ landing; answer after question and answer_start ≤ answer_end.
- `validate_pass3(out, sentence_ids, segment_ids)`: IDs exist; `refers_to` target before source; other types target after source (by sentence order, or segment order).
Tests use the Tawseel worked example from `MDs/CLIX Stage 2 Video understanding.md` as known-good input, then break one thing per test.

## Left to the builder
Message wording; helper names.
