# CLIX — Handoff Summary (for continuing on a new account)

Written 2026-11-29. Read this first, then `CLAUDE.md` (project rules for Claude) and `docs/plan.md` (stage-by-stage build plan).
To continue with Claude on the new account: open this folder in Claude Code (or attach it), and say
"Read docs/HANDOFF.md and CLAUDE.md, then continue from 'Where we stopped'."

---

## 1. What CLIX is

- Graduation project (Misr International University, team of 6, **no budget, free/open-source tools only**).
- Turns long videos (podcasts first, **Egyptian Arabic–English code-switching**) into short clips with a topic, a hook, and a score.
- GitHub: `O-Abdelghany/CLIX-Agentic-Clipping-Platform`, branch `proposal-branch`. Local folder:
  `OneDrive - Misr International University\Documents\CLIX\CLIX-Agentic-Clipping-Platform`.
- Stack: Python 3.11 (`.venv`), LangGraph, Groq (Whisper + LLM), librosa, FFmpeg, yt-dlp, Streamlit (old demo), website in plain HTML/JS (three.js).

## 2. The pipeline (decided)

| Stage | Name | What it does | Status |
|---|---|---|---|
| S0 | Ingest | YouTube link or file → 16 kHz mono audio + source.json | ✅ done (`app/stage0/ingest.py`) |
| S1 | Video Analysis | transcript, speakers, voice (loudness+pitch), events (silence/laughter/music) | ✅ done, ear checks left |
| S2 | Understanding | topics, Q&A pairs, stories | ⏭ next |
| S3 ↔ S4 | Clip Discovery ↔ Evaluation & Ranking (loop, max 2–3 rounds) | build clip candidates, score them independently | later |
| S5 | Editing Planning | cuts, 9:16 framing, captions plan | later |
| S6 | Rendering | FFmpeg cut + captions | later |
| S7 | Human Review | approve / adjust / download | open question: keep simple or drop |

Rules: every stage writes to `episodes/<id>/stage<N>/`; one clock in **seconds**; every item has start/end/confidence (`null` if the tool gives none — never invented).

## 3. Clip criteria (OpusClip-style, decided)

- **Gates (must pass):** full sentences, a question keeps its answer, no ads.
- **Core (70%):** topic, hook, self-contained, value, complete moment, speakers.
- **Boosters (30%):** reactions ×2, energy, goal/trend fit.
- Each criterion scored 1–5 **with evidence**, shown as a grade. The evaluator must not see the builder's scores.

## 4. Stage 1 — what was built (detailed)

Outputs in `episodes/<id>/stage1/`: `episode.json`, `transcript.json`, `speakers.json`, `voice.json`, `events.json`, `checks.json`, `raw/` (Groq cache).

| File | What it does |
|---|---|
| `app/stage1/transcribe.py` | Groq `whisper-large-v3` (verbose_json, word+segment timestamps). Splits audio into ~600 s chunks cut at silences (Groq free tier: 25 MB limit). Caches each chunk's answer in `stage1/raw/` so reruns cost no quota. Retries on 429/5xx. `MIXED_PROMPT` = Egyptian+English example sentence. Local fallback: faster-whisper. |
| `app/stage1/build.py` | Groups words into sentences (punctuation mode; pause > 1.2 s also ends a sentence), assigns speakers, builds voice points, writes the 5 files. |
| `app/stage1/validate.py` | 11 automatic checks + 6 manual "ear" checks → `checks.json`. |
| `app/stage1/speakers.py` | pyannote `speaker-diarization-community-1` (free, needs HF_TOKEN + accepted conditions). Audio passed in memory (avoids Windows FFmpeg issues). Labels SPK1, SPK2… |
| `app/stage1/sound_events.py` | PANNs (AudioSet) laughter + music detection. `ensure_panns_files()` downloads the model with Python because Windows has no `wget`. |
| `app/preprocessing/pitch.py` | librosa pYIN pitch (team's existing code). |
| `app/stage0/ingest.py` | ffmpeg + yt-dlp download (audio only). YouTube blocks cloud servers → download from home internet. |
| `app/run.py` | One command for S0+S1 (see §6). |
| `tests/test_stage0_1_tools.py`, `tests/test_stage1.py` | 23 offline tests (network mocked). All pass. |
| `scripts/stage1_tests.py` + `run_stage1_test.bat` | Compares 4 transcription settings. |
| `scripts/stage1_full.py` + `run_stage1_full.bat` | Runs Stage 1 with every tool on (installs torch, panns-inference, pyannote.audio). |

### Bugs found by real runs and fixed
1. Words landing outside their sentence (Groq segments overlap) → words assigned in time order; sentence times = min/max of word times.
2. Times past the audio end → `clamp()`.
3. Broken sentences ("It" | "depends.") → punctuation mode + 1.2 s pause rule.
4. PANNs failing on Windows (`wget` missing) → Python download.
5. pyannote file decoding on Windows → pass waveform in memory.

### Transcription settings test (She's Next Arabic podcast, 300 s)

| Setting | Confidence | English words kept in Latin letters |
|---|---|---|
| language=ar | 0.822 | 56 |
| auto | 0.815 | 61 |
| **auto + mixed prompt (chosen)** | 0.792 | **188** |
| English clip (en, no prompt) | 0.874 | — |

Chosen defaults: Egyptian/mixed → `--language auto --prompt mixed`; English → `--language en --prompt none`. No prompt leakage found.

### Final Stage 1 run (all tools on)

| Episode | Checks | Speakers |
|---|---|---|
| ar_mixed | 9 pass, 0 fail | SPK1 280 s, SPK2 15 s (13 turns) |
| en_richard | 8 pass, 1 warn (pitch empty on unvoiced sounds — normal), 0 fail | SPK1 |

Note: the test forced the speaker count (2 / 1). For real podcasts, let pyannote count, or pass `--speakers N`.

## 5. Other things made in this chat

| Thing | Where |
|---|---|
| 3D cinematic website (metal film reel on scroll, CLIX logo) | `website/` (open `website/index.html`) |
| Project Map data (Floorplan-style: what connects to what) | `docs/project_map.json`, generator `scripts/make_map.py` |
| Build plan (all stages + clip criteria) | `docs/plan.md` |
| Claude project rules | `CLAUDE.md` |
| Project skills (from GitHub repos the user picked) | `.claude/skills/clix-dev-workflow`, `clix-model-gateway`, `clix-trend-context` |
| Old pitch experiments (JSON/PNG in repo root) | `pitch_*.json`, `pitch_*.png` |
| Test videos | `test videos input/` |

Claude artifacts on the OLD account (may not be visible from the new account — the website files above are the real copy):
Test Bench (view each stage's output), Project Map viewer, 3D website, Build Plan doc, Stage 1 Final Results doc.

## 6. How to run

```
.venv\Scripts\python.exe -m app.run --id <name> --url <youtube link>            # or --file <video>
   [--start S --length L] [--language auto|ar|en] [--prompt mixed|none]
   [--speakers N] [--no-speakers] [--no-events] [--local-whisper]
.venv\Scripts\python.exe -m unittest tests.test_stage0_1_tools tests.test_stage1
```
Or double-click `run_stage1_full.bat`. Needs `ffmpeg` on PATH.
`.env` (git-ignored) must contain `GROQ_API_KEY=` and `HF_TOKEN=` (see `.env.example`). Never paste keys into chats.

## 7. Decisions + rejected options

- **Groq whisper-large-v3** kept: fastest free option, good code-switching with the mixed prompt.
- Considered (not tested yet): Groq whisper-large-v3-turbo (faster, less accurate), Egyptian code-switching Whisper turbo (`mohammedaly22/whisper-large-v3-turbo-egyptian-code-switching`, MIT, no published WER), Qwen3-ASR-1.7B (Jan 2026, needs GPU + its forced aligner for word times).
  **Rejected:** Metro-ASR Small — very fast but ~36% WER on code-switching.
  Plan: an "ASR bake-off" on ~10 min hand-corrected Egyptian podcast audio (WER, speed, English kept). Needs the team's GPU model.
- YouTube: download audio only, from home internet (cloud IPs get "Sign in to confirm").
- Pitch is a delivery measurement, not an emotion/engagement score.

## 8. Where we stopped / to-do

1. **Ear checks 12–17** for Stage 1 (listen and compare with transcript/speakers).
2. **Commit the work** — almost everything above is uncommitted (`git status`). Do NOT commit `.env`.
3. **Security:** API keys were pasted in the old chat. Create new Groq + Hugging Face keys, delete the old ones, update `.env`. The old Groq key is also in git history (commit 6d47a59).
4. **Next build step: Stage 2 (Understanding)** — topics, Q&A pairs, stories from `transcript.json` + `speakers.json`.
5. Optional: ASR bake-off (tell Claude the GPU model).
6. Open questions: keep Stage 7 as a simple review page or drop it? Demo date?
