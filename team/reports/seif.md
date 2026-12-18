# Reports: Seif

Status, questions and proposals for ammar, newest first. Only Seif's Claude writes here (format in `team/README.md`).

## 2026-12-18 — Stage 1 speed and speaker tests (on Seif's PC)
Status: done (code on branch team-seif, merged with main's GPU change; all 221 tests OK). How to run: `docs/STAGE1_HOWTO.md`
What happened:
- Stage 1 steps now run in parallel (Groq transcription, speakers, pitch, laughter/music). The audio
  is decoded once and shared. `voice_points` uses `bisect` instead of a linear search (31 s -> 1 s).
  A fresh 2 h podcast went from about 6 min to 143 s with local pyannote speakers.
- Full fresh Stage 1 runs:

| Episode | Length | Speakers | Stage 1 time | Notes |
|---|---|---|---|---|
| ABtalks 272 (Anas / Aya) | ~2 h | pyannoteAI cloud, `--speakers 2` | 106 s | exactly 2 speakers |
| ABtalks with Angham (ch.163) | 2 h 14 m | pyannoteAI cloud | 112 s | Groq 95 s, pitch 91 s, cloud 78 s, laughter 17 s; Stage 0 +18 s |
| Yagoub Alfarhan (ch.127) | 2 h | local pyannote | 153 s | |

- Tried and rejected: TF32 (slower, 170 s); half precision (110 s, but merged 4 speakers into 2).
- Speakers: without a speaker count, both local pyannote and pyannoteAI invented tiny extra speakers.
  With `--speakers 2`, pyannoteAI precision-2 gave exactly 2 on ABtalks 272. With no API key the
  code falls back to local pyannote by itself.
- Transcriber: kept Groq whisper-large-v3. It beat ElevenLabs Scribe v3 in Seif's listening test,
  and was faster (about 2 s vs 6 s per 2-min clip). Local large-v3 stays as the offline backup.
- Known failing check: "event split at a chunk edge" (existed before these changes).
Questions for ammar: none
Proposals:
- pyannoteAI (cloud speakers) is **free only for a 30-day trial (150 h)**, then paid (from about
  €19/month, precision model about €0.11 per audio hour). Proposal: use it only while the trial lasts
  (e.g. for the dataset episodes), and keep local pyannote as the default so nothing depends on a paid
  service. Passing the speaker count (`--speakers N`) helps both tools. ammar decides.

## 2026-12-18 — Decisions & changes
- What: Stage 1 runs its steps in parallel, decodes audio once, faster `voice_points` (bisect).
  Why: a 2 h episode took ~6 min; now ~2-2.5 min. Needed before running Stage 1 on whole episodes.
  Files: `app/run.py`, `app/stage1/*`, `app/preprocessing/pitch.py`, `app/preprocessing/gpu_viterbi.py`,
  `app/schemas/stage1.py`, tests, `scripts/timed_stage1.py`, `docs/STAGE1_HOWTO.md`,
  `requirements-stage1.txt`, `.env.example` (key names only), `.gitignore` (+ mp4/webm)
  Where: branch team-seif. Merge note: main's GPU change (CPU fallback per model) kept in
  `sound_events.py` and `speakers.py`; our parallel steps run on top of it.
- What: optional pyannoteAI cloud speakers with a speaker-count option, local pyannote fallback.
  Why: fewer invented speakers when the count is given; trial is free, paid after (see proposal).
  Files: `app/stage1/speakers.py`, `scripts/compare_pyannoteai.py`, `tests/test_speakers_cloud.py`
  Where: branch team-seif
- What: rejected TF32 and half precision for speakers; kept Groq whisper-large-v3 as the transcriber.
  Why: TF32 slower; half precision merged speakers; Groq beat Scribe v3 by ear and on speed.
  Files: none
  Where: decision only
- What: team data clone set up at `D:\clix_kit` (branch `team-seif`); old kit data moved from
  `E:\clix_kit`. ABtalks clip downloads run at `workers` 4 / `sleep_s` 1 in my own `my_config.json`
  (Seif's choice, to save time; kit default is 2 / 3). Got 5 "not a bot" errors out of 332 clips.
  Why: Seif had no time for the slow setting.
  Files: `data_kit/my_config.json` (not committed, local only)
  Where: local setting
