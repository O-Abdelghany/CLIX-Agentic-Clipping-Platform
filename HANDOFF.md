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

1. **Models run free on your own laptop through Ollama** (decided by ammar 2026-12-19, see §7).
   Install Ollama (ollama.com), then once:
   `ollama pull gemma4:e4b` (builder, architecture 2, titles, LLM scorer) and
   `ollama pull qwen3.5:9b` (the checker, a different model). `.env.example` is already set up for this.
   Gemini / Groq keys are optional, only for small tests (`GEMINI_API_KEY`, `GROQ_API_KEY` in `.env`;
   never in `.env.example`, never commit `.env`). Stage 1's Whisper still uses a Groq key.
2. Check the model works: `python -m app.llm check`
3. Run the tests (no keys or internet needed, all models are faked): `python -m unittest discover tests`
   → 327 tests, all pass (2026-12-19).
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

## 4. What is running right now (2026-12-19)

A real run on the **two test episodes** on ammar's PC (thread "Pick test episodes and build debug page"):

- `mj6zCLkkIiI`: Ma3 Kamel E7tiaty, Walid El-Mogazy, 82 min. **Stage 1 done and closed.**
- `ZGyswgp9Kc8`: Waie 85 "إيه هو التدين و يعني إيه ملتزم؟", 91 min. **Stage 1 done and closed.**
- Videos (720p, original audio) are in `data/episodes/_source_video/`.
- Status at 17:10 Cairo time:
  - Scores: only the `trained` option finished (`stage3/scorer/trained_scores.csv` for both). The
    zero-shot and few-shot runs stopped right away (see `data/episodes/_runs/score.log`).
  - Architecture 1 (scorer): Kamel finished with **1 clip, 1 edit plan, 1 video**. Waie was running.
  - Architecture 2 (direct): Waie gave **0 accepted clips** (`direct.log`); worth checking why in the
    debug page.
  - Logs and run scripts: `data/episodes/_runs/` (`score_all.ps1`, `arch1_all.ps1`, `direct_all.ps1`).
- Stage 1 for these was run with the team's Stage 1 code (`clix-data-kit-wt`, branch `data-kit-stage1`)
  by `data/episodes/_runs/test_eps_stage1.py`.

If ammar's run stops halfway, the next person continues from here. Closed stages are not redone.

## 5. Known problems

1. **Trained scorer fails with `No module named 'sentence_transformers'`** when run with the normal
   Python. Run it from an environment that has `sentence-transformers` (§2 step 5).
2. **The saved trained scorer was trained with the old encoder `BAAI/bge-m3`.** The approved encoder is
   now `Qwen/Qwen3-Embedding-0.6B`. Retrain (`python -m scorer_compare retrain`) before comparing.
3. **Free online tiers are too small for real use** (Gemini ~20, Groq ~100 requests a day; one episode
   needs ~58). That is why the default is now local Ollama. Online, Gemini is also often busy (HTTP 503).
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

## 7. Models (DECIDED by ammar 2026-12-19: everything runs free on the laptop)

Production runs on the laptop GPU (RTX 4070, 8 GB) through local Ollama. *Why:* free online tiers allow
only ~20 (Gemini) / ~100 (Groq) requests a day, and one episode needs ~58. All are settings in `.env`.

| Job | Model |
|---|---|
| Builder, architecture 2, titles, LLM scorer (zero-shot / few-shot) | Ollama `gemma4:e4b` |
| Checker (must differ from the builder) | Ollama `qwen3.5:9b`, 8K context (`CLIX_CHECKER_OLLAMA_NUM_CTX=8192`) to fit 8 GB |
| ML classifier encoder | `Qwen/Qwen3-Embedding-0.6B` |
| Fine-tuned scorer (LoRA) | `google/gemma-4-E2B-it` (better on Egyptian Arabic than small Qwen; batch 2 x 8) |
| Optional online, for small tests | Gemini `gemini-4-hydrogen`, Groq `qwen/qwen3.8-27b` |

This replaces the morning's online-first choice (Gemini Hydrogen + Groq checker) that some older notes
still mention.

## 8. Rules that matter most

- Free and open-source only. Each person uses **their own** free keys.
- Only `app/llm.py` calls a model. Model names live in `.env` (see `.env.example`).
- Never commit `.env`, keys, or big data. Don't change a teammate's code without asking ammar.
- One step at a time; explain simply; test with fake models; report what actually happened.
