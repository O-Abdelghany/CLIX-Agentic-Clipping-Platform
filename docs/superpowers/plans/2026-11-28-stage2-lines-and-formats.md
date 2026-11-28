# Stage 2 steps 2–3 Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans (inline, per CLAUDE.md). Steps use checkbox syntax.

**Goal:** Text lines + token estimate for the passes, and Pass 1–3 output formats with ID validators.
**Architecture:** see spec. **Tech Stack:** Python 3.13, Pydantic 2, unittest.
**Spec:** `docs/superpowers/specs/2026-11-28-stage2-lines-and-formats-design.md`

## Global Constraints
- Never change Arabic text; UTF-8; no model calls; no new libraries.
- Token numbers are always labeled "estimated".
- Validators never raise on bad model output; they return problems.

## Review Focus
1. Sentence text containing `|` or newlines → line still has 3 fields when split with maxsplit=2. → Task 1 `test_short_line_newline`.
2. Event before the first sentence / after the last → still attached, not dropped. → Task 1 `test_event_before_first_sentence`.
3. `pass2_lines` with an unknown start/end ID → `ValueError` with the ID (code bug, not model output). → Task 1 `test_unknown_range_id`.
4. Model returns segments out of order or overlapping → problems, no crash. → Task 2 `test_segments_overlap`.
5. Moment with all parts null → valid (empty answer allowed). → Task 2 `test_parts_all_null_ok`.

### Task 1: lines.py (+ CLI)
Files: `app/stage2/lines.py`, `tests/test_stage2_lines.py`. Consumes `load_stage1`, `Stage1Data`.
Tests: `test_short_line`, `test_short_line_newline`, `test_pass1_text_all_sentences`, `test_event_marker_formats`, `test_pass2_lines_markers_and_context`, `test_event_before_first_sentence`, `test_unknown_range_id`, `test_estimate_tokens`, `test_cli_prints_estimate`.
RED → implement → GREEN → commit `feat: Stage 2 text lines and token estimate`.

### Task 2: stage2 schemas + validators
Files: `app/schemas/stage2.py`, `app/stage2/validate.py`, `tests/test_stage2_formats.py` (worked-example data built in the test).
Tests: `test_worked_example_valid` (all three passes, zero problems), `test_unknown_sentence_id`, `test_segments_gap`, `test_segments_overlap`, `test_segments_do_not_cover_end`, `test_bad_kind_rejected` (ValidationError), `test_parts_out_of_order`, `test_part_outside_moment`, `test_parts_all_null_ok`, `test_answer_before_question`, `test_unknown_event_id`, `test_refers_to_points_forward`, `test_continues_points_back`, `test_unknown_segment_in_link`, `test_empty_answers_ok`.
RED → implement → GREEN → commit `feat: Stage 2 pass formats and ID checks`.

### Task 3: docs
Update CLAUDE.md current step (→ step 4/5: answer key and Pass 1, after model discussion) and Commands; commit.
