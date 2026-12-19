# CLIX handoff (2026-12-19)

Written by ammar's Claude on 2026-12-19, so any teammate can continue right away.
**For Claude:** read this file first, then `CLAUDE.md`, then `docs/CLIX_TEAM_CONTEXT.md` (on the team repo's `main`).
Then say what you understood and ask which step to take. Do one step at a time.

---

## 1. Where the code is

There are **two codebases** in the team repo `O-Abdelghany/CLIX-Agentic-Clipping-Platform`. They have
separate git histories, so don't try to merge one into the other.

| What | Branch | Folder on ammar's PC |
|---|---|---|
| Stage 0 + Stage 1 (Seif's), data kit, team plan, team channel | `main` (+ `data-kit-stage1`) | `CLIX-Agentic-Clipping-Platform`, `clix-data-kit-wt` |
| **The pipeline after Stage 1** (scorer, Stage 3, edit plan, render, review, debug page) | **`ammar/handoff-2026-12-19`** | `CLIX Code` |

`ammar/handoff-2026-12-19` holds everything ammar built. Older branches are inside its history:
`ammar/stage5-edit-plan` ⊃ `ammar/stage3-builder` ⊃ `ammar/scorer-comparison` ⊃ the old Stage 2 branches.
The newest commit ("Handoff snapshot") also holds work that was not committed before: the approved
model settings, the Groq provider, new tests, `replay/` (YouTube "most replayed" graphs) and
`data_collection/` (ammar's clip collection scripts and results).

## 2. How to start (each teammate, once)

```powershell
git clone https://github.com/O-Abdelghany/CLIX-Agentic-Clipping-Platform.git clix-pipeline
cd clix-pipeline
git checkout ammar/handoff-2026-12-19
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

1. Put **your own** free keys in `.env` (never in `.env.example`, never commit `.env`):
   - `GEMINI_API_KEY` from Google AI Studio (builder, architecture 2, titles, LLM scorer).
   - `GROQ_API_KEY` from console.groq.com (the checker, and Stage 1's Whisper).
2. Check the keys: `python -m app.llm check`
3. Run the tests (no keys or internet needed, all models are faked): `python -m unittest discover tests`
   → 325 tests, all pass (2026-12-19).
4. Install FFmpeg for rendering: `winget install Gyan.FFmpeg`.
5. The trained scorer needs extra packages: `pip install sentence-transformers transformers`
   (ammar used a separate `.venv-scorer` for this). Without them, `--option trained` fails (see §5).

**Data is not in git** (too big): `data/` (test episodes, ~630 MB), `dataset/` (Stage 1 of 16 Kamel
episodes + the window table, ~400 MB), `data_collection/cache/` (5 GB of audio). Ask ammar for a zip
(Google Drive) if you need them. The trained scorer model itself *is* in git: `runs/scorer/model/`.

## 3. What is built (all tested with fake models)

```
Stage 1 output ─► scorer (4 options) ─► Stage 3 arch 1: builder ─► checker ─┐
              └──────────────────────► Stage 3 arch 2: direct  ─► checker ─┴► Stage 5 edit plan ─► Stage 6 render ─► Stage 7 review
```

| Piece | Command | Output |
|---|---|---|
| Score a new episode (arch 1 input) | `python -m scorer_compare score --episode data/episodes/<id> --option trained\|fewshot\|zeroshot\|finetuned` | `stage3/scorer/<option>_scores.csv` |
| Stage 3 arch 1: builder + checker | `python -m app.checker.run data/episodes/<id> [--scores <csv>]` | `stage3/` |
| Stage 3 arch 2: direct (LLM reads 20-min chunks) + same checker | `python -m app.direct.run data/episodes/<id>` | `stage3/direct/` |
| Stage 5 edit plan (play order, captions, title) | `python -m app.edit.run data/episodes/<id> --from scorer\|direct` | `stage5/<arch>/CLIP01.json` |
| Stage 6 render (FFmpeg, 9:16 blurred background, burned Arabic captions) | `python -m app.render.run data/episodes/<id> --from scorer\|direct` | `stage6/<arch>/CLIP01.mp4` |
| Stage 7 review page (approve / reject / move start-end / export) | `python -m app.review.server data/episodes/<id>` → http://127.0.0.1:8765 | `stage7/`, `final/` |
| **The whole pipeline, one command** | `python -m app.graph.pipeline data/episodes/<id> --arch scorer\|direct [--option trained]` | all of the above |
| **Debug page** (read only: every stage's input/output, the scorer options and both architectures side by side, every prompt and answer) | `python -m app.debug.server data/episodes/<id>` → http://127.0.0.1:8766 | – |
| Retrain the scorer from the dataset | `python -m scorer_compare retrain` | `runs/scorer/` |

**Closed stages:** when a stage finishes, `closed.json` in the episode folder records its files.
The pipeline skips a closed stage and reuses its output, and the stage's own command refuses to
overwrite it. Stage 1 of both test episodes is closed.

## 4. What is running right now (2026-12-19, ~16:20 Cairo time)

A real run on the **two test episodes** on ammar's PC (thread "Pick test episodes and build debug page"):

- `mj6zCLkkIiI`: Ma3 Kamel E7tiaty, Walid El-Mogazy, 82 min. **Stage 1 done and closed.**
- `ZGyswgp9Kc8`: Waie 85 "إيه هو التدين و يعني إيه ملتزم؟", 91 min. **Stage 1 done and closed.**
- Videos (720p, original audio) are in `data/episodes/_source_video/`.
- Now: scoring both episodes with every scorer option (`data/episodes/_runs/score_all.ps1`, log
  `score.log`), then the pipeline with architecture 1 and architecture 2, then a check in the debug page.
- Stage 1 for these was run with the team's Stage 1 code (`clix-data-kit-wt`, branch `data-kit-stage1`)
  by `data/episodes/_runs/test_eps_stage1.py`.

If ammar's run stops halfway, the next person continues from here. Closed stages are not redone.

## 5. Known problems

1. **Trained scorer fails with `No module named 'sentence_transformers'`** when run with the normal
   Python. Run it from an environment that has `sentence-transformers` (§2 step 5).
2. **The saved trained scorer was trained with the old encoder `BAAI/bge-m3`.** The approved encoder is
   now `Qwen/Qwen3-Embedding-0.6B`. Retrain (`python -m scorer_compare retrain`) before comparing.
3. **Gemini's main model is often busy (HTTP 503).** The code waits and retries; it is slow, not broken.
4. **Groq refused Python's default user agent (HTTP 403, error 1010).** Fixed: every request now sends
   `User-Agent: clix-pipeline/1.0`.
5. **Dataset episodes are audio only**, so rendering them fails ("matches no streams"). Only episodes
   downloaded with video (like the two test episodes) can be rendered.
6. **Waie test episode found no sound events** (`stage1/raw/sound_events.json` is `[]`), so no
   laughter. Check by ear; this is the laughter proposal to Seif in the team plan.
7. **Never tested for real yet:** the 4 scorer options on a new episode, the title model, the YouTube
   "download only the clip span" path in render, the fine-tuned scorer (only a fake model).
8. Stage 1 processing of the training data is **paused at 16 of 40 episodes** (Groq free limit).

## 6. The exact next step

1. Finish the real run on the 2 test episodes (§4): scores for all options → pipeline with
   `--arch scorer` and `--arch direct` → open the debug page.
2. Look at the results in the debug page: do the scorer options agree, which architecture gives better
   final clips, and how do they compare with the YouTube "most replayed" graph (in `replay/heatmaps/`).
3. Write down what is broken, one problem at a time, and fix it (tests first).
4. Only after that: retrain the scorer with the new encoder and resume Stage 1 on the training data.

## 7. Rules that matter most

- Free and open-source only. Each person uses **their own** free keys.
- Only `app/llm.py` calls a model. Model names live in `.env` (see `.env.example`).
- Never commit `.env`, keys, or big data. Don't change a teammate's code without asking ammar.
- One step at a time; explain simply; test with fake models; report what actually happened.
