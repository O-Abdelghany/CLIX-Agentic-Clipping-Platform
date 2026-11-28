# Stage 2, step 1: load and check Stage 1 files (design)

Approved by ammar on 2026-11-28.

## Why

Stage 2 must never build on broken Stage 1 data. Step 1 reads the five Stage 1 files and runs the 11 code checks from `MDs/CLIX What Stage 1 must deliver.md` (checklist rows 1–11). There is no real Stage 1 delivery yet, so we test against small synthetic files that follow the spec.

## Goals / non-goals

- Goal: Pydantic models for `episode.json`, `transcript.json`, `speakers.json`, `voice.json`, `events.json`.
- Goal: one function that loads a `stage1/` folder and returns the data plus a report of every problem, tagged with its checklist number.
- Non-goal: building Pass 1/Pass 2 text lines, token counting (step 2). No model calls.
- Anti-goal: crashing the job on bad input, or silently "fixing" Stage 1 data.

## Approaches

1. **Strict Pydantic** (all rules as validators): first failure raises; problems are not grouped by check number. Rejected.
2. **Loose Pydantic + plain-code checks** (chosen): models check types and required fields only; each checklist rule is a small function that adds problems to a report. All problems are collected in one run.
3. **No Pydantic, plain dicts**: breaks the CLAUDE.md rule "validate with Pydantic". Rejected.

## Design

- `app/schemas/stage1.py`: `Episode`, `Word`, `Sentence`, `Turn`, `VoicePoint`, `VoiceFile`, `Event`. Confidence is `float | None`. Word `start`/`end` may be `None` (WhisperX words with no timing). `LANGUAGES = ("ar", "en", "mixed")` and `EVENT_TYPES = ("laughter", "silence", "music")` are constants.
- `app/stage2/prep.py`:
  - `Problem(check: int, level: "error"|"warning", item_id: str|None, message: str)`
  - `CheckReport(problems)`, with `.errors`, `.warnings`, `.ok` (no errors).
  - `load_stage1(folder) -> (Stage1Data | None, CheckReport)`. Checks 1–2 failures stop early with data `None`.
  - Command: `python -m app.stage2.prep <episode folder or stage1 folder>` prints the report; exit code 1 when there are errors.
- Levels: checks 1–7 are errors. Check 8 (untimed words counted), check 9 (voice cadence ~1 s, units stated), checks 10–11 (chunk-edge heuristics) are warnings. Exception: missing `units` for a measurement in check 9 is an error, since the numbers cannot be read without it.
- Chunk-edge tolerance: 0.3 s (my call; a constant).
  - Check 10: two consecutive sentences around an edge with the same normalized text (repeat), or same speaker with a gap ≤ 0.3 s that contains the edge (possibly broken).
  - Check 11: two events of the same type and speaker with a gap ≤ 0.3 s that contains the edge.
- Check 4 covers sentence, turn and event IDs; sentences must be in time order by start.
- Check 3 also covers words and voice points that have times.
- Arabic: files read as UTF-8; text normalized (diacritics, tatweel, punctuation, whitespace, case) only for comparison in check 10.
- Fixtures: `tests/fixtures/synthetic_001/stage1/`, a small valid episode with mixed Arabic–English text, overlaps, laughter, one untimed word, one chunk edge. Tests copy it to a temp folder and break one thing per test.

## Left to the builder

Message wording, exact helper names.
