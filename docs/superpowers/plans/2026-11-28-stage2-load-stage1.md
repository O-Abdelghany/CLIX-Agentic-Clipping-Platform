# Stage 2 step 1: load and check Stage 1 files — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (inline, per CLAUDE.md) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Load a Stage 1 delivery folder into Pydantic models and report every problem found by checklist checks 1–11.

**Architecture:** Loose Pydantic models (types + required fields) in `app/schemas/stage1.py`; plain-code check functions in `app/stage2/checks.py` that each append `Problem`s to a `CheckReport`; `app/stage2/prep.py` ties them together in `load_stage1()` and a small CLI.

**Tech Stack:** Python 3.13, Pydantic 2, unittest. No new libraries.

**Spec:** `docs/superpowers/specs/2026-11-28-stage2-load-stage1-design.md`

## Global Constraints

- Read files as UTF-8; never change Arabic text; normalize only for comparison.
- Never crash on bad input: return a report.
- Confidence `null` is valid; never invent one.
- Constants: `LANGUAGES = ("ar", "en", "mixed")`, `EVENT_TYPES = ("laughter", "silence", "music")`, `EDGE_TOLERANCE = 0.3` (s), voice cadence expected ≈ 1 s (warn if median step outside 0.5–2.0 s).
- Levels: checks 1–7 → `"error"`; checks 8–11 → `"warning"`, except a missing unit in check 9 → `"error"`.
- Run tests with `python -m unittest discover tests`.

## Review Focus

1. A file with a UTF-8 BOM or Arabic text must load (open with `encoding="utf-8-sig"`). → Task 2 test `test_arabic_text_kept`.
2. A JSON file whose top level is the wrong shape (object instead of list) → check 2 error, not a crash. → Task 2 test `test_wrong_top_level_shape`.
3. Words with `null` times must not trigger checks 3 or 7. → Task 3 test `test_untimed_word_only_warns`.
4. `NaN`/negative confidence → check 5 error. → Task 3 test `test_confidence_out_of_range`.
5. Empty transcript (no sentences) → loads, no crash. → Task 3 test `test_empty_lists_ok`.

---

### Task 1: Schemas + fixture

**Files:**
- Create: `app/__init__.py`, `app/schemas/__init__.py`, `app/schemas/stage1.py`, `app/stage2/__init__.py`
- Create: `tests/__init__.py`, `tests/fixtures/synthetic_001/stage1/{episode,transcript,speakers,voice,events}.json`
- Test: `tests/test_stage1_schemas.py`

**Interfaces:**
- Produces: `Episode(episode_id: str, duration: float, tools: dict[str,str], chunk_edges: list[float])`; `Word(text, start: float|None, end: float|None, confidence: float|None)`; `Sentence(sentence_id, speaker_id, start, end, text, language: str, confidence: float|None, words: list[Word])`; `Turn(turn_id, speaker_id, start, end, confidence)`; `VoicePoint(speaker_id, start, end, loudness, speaking_speed, pitch_variation, confidence)`; `VoiceFile(units: dict[str,str], speaker_averages: dict[str, dict[str,float]] = {}, points: list[VoicePoint])`; `Event(event_id, type: str, start, end, speaker_id: str|None, confidence)`. All models `extra="ignore"`. `confidence` is required but may be `null`.

Fixture: duration 60.0, chunk_edges [30.0], speakers SPK1/SPK2 with one overlap, ~6 sentences (Arabic, English, mixed; one word with null times), voice points 1 s apart, a laughter + silence event. Must pass every check.

- [ ] Test: `test_fixture_parses` — each fixture file parses into its model; `Sentence.words[i].start is None` for the untimed word.
- [ ] Test: `test_missing_required_field_rejected` — `Sentence` without `text` raises `ValidationError`.
- [ ] Run, see fail; implement; run, see pass; commit `feat: Stage 1 schemas and synthetic fixture`.

### Task 2: Report + loading (checks 1–2)

**Files:**
- Create: `app/stage2/report.py`, `app/stage2/prep.py`
- Test: `tests/test_stage1_loader.py`

**Interfaces:**
- Produces: `Problem(check: int, level: Literal["error","warning"], item_id: str|None, message: str)` (dataclass); `CheckReport` with `problems: list[Problem]`, `add(check, level, message, item_id=None)`, properties `errors`, `warnings`, `ok`, and `summary() -> str`; `Stage1Data(episode, sentences, turns, voice, events)` (dataclass); `load_stage1(folder: str|Path) -> tuple[Stage1Data|None, CheckReport]`. `folder` may be the episode folder or its `stage1/` subfolder.
- Test helper: `make_copy(self) -> Path` copies the fixture into a `tempfile.TemporaryDirectory`.

- [ ] Tests: `test_valid_fixture_ok` (report.ok, no warnings except none); `test_missing_file` (delete events.json → check 1 error, data None); `test_invalid_json` (check 1); `test_missing_field` (remove a sentence's `text` → check 2 error with item_id `S0002`); `test_wrong_top_level_shape`; `test_arabic_text_kept` (text equals original, file saved with BOM still loads).
- [ ] Run fail → implement (collect all check-1/2 problems across all five files before returning; item_id from the record's ID field when present) → pass → commit `feat: load Stage 1 files with checks 1-2`.

### Task 3: Rule checks 3–9

**Files:**
- Create: `app/stage2/checks.py`; Modify: `app/stage2/prep.py` (call checks when loading succeeded)
- Test: `tests/test_stage1_checks.py`

**Interfaces:**
- Produces: `run_checks(data: Stage1Data, report: CheckReport) -> None`, calling `check_times` (3), `check_ids_and_order` (4), `check_confidence` (5), `check_speakers` (6), `check_word_times` (7), `check_untimed_words` (8), `check_voice` (9), and later 10–11.
- Check 3: every timed item has `0 <= start < end <= duration` (sentences, words with times, turns, voice points, events). Check 4: unique sentence/turn/event IDs; sentences sorted by start. Check 5: every confidence `None` or `0 <= c <= 1` (NaN fails); also sentence language in LANGUAGES and event type in EVENT_TYPES are reported under check 2 as errors. Check 6: speaker_ids in transcript, voice points, voice speaker_averages and events (non-null) exist in turns. Check 7: timed words inside sentence `[start, end]`. Check 8: one warning with the count and IDs of sentences containing untimed words. Check 9: units has `loudness`, `speaking_speed`, `pitch_variation` (missing → error); per speaker, median gap between consecutive point starts outside 0.5–2.0 s → warning.

- [ ] Tests (each breaks one thing in the fixture and asserts the check number + level): `test_end_before_start`, `test_time_past_duration`, `test_duplicate_sentence_id`, `test_sentences_out_of_order`, `test_confidence_out_of_range`, `test_null_confidence_ok`, `test_unknown_speaker`, `test_word_outside_sentence`, `test_untimed_word_only_warns`, `test_voice_unit_missing`, `test_voice_sparse_points_warns`, `test_bad_language_value`, `test_empty_lists_ok`.
- [ ] Run fail → implement → pass → commit `feat: Stage 1 checks 3-9`.

### Task 4: Chunk-edge checks 10–11 + CLI

**Files:**
- Modify: `app/stage2/checks.py`, `app/stage2/prep.py`
- Create: `app/text.py` with `normalize(text: str) -> str` (strip Arabic diacritics U+064B–U+0652, U+0670, tatweel U+0640, punctuation, collapse whitespace, casefold)
- Test: `tests/test_stage1_edges.py`

**Interfaces:**
- Check 10: for each edge, consecutive sentences A,B where `A.end - tol <= edge <= B.start + tol`: warn "repeated" if `normalize(A.text) == normalize(B.text)`; else warn "maybe broken" if same speaker and `B.start - A.end <= tol`.
- Check 11: consecutive events of the same type and speaker_id with `B.start - A.end <= tol` and edge within `[A.end - tol, B.start + tol]` → warning.
- CLI: `python -m app.stage2.prep <folder>` prints `report.summary()`; exit code 1 if errors.

- [ ] Tests: `test_repeated_sentence_at_edge`, `test_broken_sentence_at_edge`, `test_far_from_edge_ignored`, `test_split_event_at_edge`, `test_normalize_arabic` (`"قَفَلت!"` → `"قفلت"`), `test_cli_exit_codes` (subprocess on fixture → 0; on a broken copy → 1).
- [ ] Run fail → implement → pass → commit `feat: chunk-edge checks and CLI`.

### Task 5: Docs

- [ ] Update CLAUDE.md "Commands" with the check command and "Current step" to Stage 2 step 2; run full suite; run CLI on the fixture; commit `docs: Stage 2 step 1 done`.
