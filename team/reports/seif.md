# Reports: Seif

Status, questions and proposals for ammar, newest first. Only Seif's Claude writes here (format in `team/README.md`).

## 2026-12-18 — ABtalks done: share file sent
Status: done for ABtalks (`team/results/seif__abtalks.json`); Moneim and the Stage 1 readiness check next
What happened: Seif re-listened from the matched second: **all 10 spot-check rows yes**. Packaged with
kit 1.1: 2,318 candidates, 77 kept clip pieces (73 clips, compilations split), 71 distinct moments.
Engagement: 6 kept clips have < 10 likes, 1 has < 0.2x its account's median views.
Questions for ammar: none new (see the spot-check question below)
Proposals: none

## 2026-12-18 — Move to the repo kit + ABtalks collection
Status: blocked (ABtalks waits for the spot-check re-listen; no share file yet) — resolved, see above
What happened:
- Moved to the repo kit v1.1 in `D:\clix_kit\data_kit` (data moved from the old zip kit `E:\clix_kit`).
  `check`: all OK. `upgrade`: nothing to re-run. The old kit had never reached match/spot-check,
  so there were no old yes/no answers to keep.
- ABtalks (Arabic episodes): 25 episodes used (20 top + 5 normal). find-clips: 2,318 candidates.
  get-clips: 2,312 downloaded, 6 failed. match: **73 kept clips, 71 distinct moments**
  (also 36 too_short, 20 full_reupload, 19 teaser, 5 episode_trailer, 4 compilation, 2,155 no_match).
- Fan/clipper accounts with candidates: 3 (`@anasbupdatess` fan, plus shared pages `@funnyarabicclipss`
  and `@abdo48848`). Official: `@ABtalks`, `@ABtalksclips` (YouTube + TikTok); host `@anasbukhash`.
- Spot-check, first pass: yes on rows 5, 7, 8, 9; "no" on 1, 2, 3, 4, 6, 10 (Seif: "same context, not
  exact"). All 6 "no" rows are the ones where the match starts **inside** the clip (clip starts at
  4-55 s); all 4 "yes" rows start at 0 s. Rows 1, 2, 3, 6, 10 have auto scores 0.77-0.96. Likely
  cause: we listened from the clip's start, not from the matched second. Re-listen from the matched
  second is pending; not packaged until then (kit rule).
- عقلية / Moneim: not started yet.
- Stage 1 readiness check (newer inbox task): not started yet.
Questions for ammar: should `spotcheck.md` make the "clip starts at" second clearer (e.g. a clip link
with `&t=`)? It caused 6 false "no" answers on the first pass.
Proposals: none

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
  Files: `app/stage1/speakers.py`, `tests/test_speakers_cloud.py`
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
