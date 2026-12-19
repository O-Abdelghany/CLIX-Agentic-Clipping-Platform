# CLIX

CLIX turns long podcast episodes (Egyptian Arabic–English code-switching, plus English) into short clips for Reels, TikTok and Shorts.
Graduation project: team of 6 students, no budget. Use only free or open-source tools. Warn before suggesting anything paid.

## Where we are

- Stage 1 (video analysis) is delivered by the Stage 1 team. Its output format is fixed by `MDs/CLIX What Stage 1 must deliver.md`.
- We are building Stage 2, then 3, then 4, then the rest, one small step at a time.
- Current step (2026-12-19): the whole path after Stage 1 is built as architecture and tested with fakes: scorer on a new episode, Stage 3 (both architectures), Stage 5 edit plan, Stage 6 render (9:16, Arabic captions), Stage 7 review page, one pipeline command. The team plan (`docs/CLIX_TEAM_CONTEXT.md` in the team repo) is newer than the stage list below. Next: ammar reviews, then real runs. Decisions to review: `docs/decisions.md`. Update this line when a step is done.

## How decisions change

Everything in this file and the design docs is the **current plan**: build on it as written. It is not frozen. Stages, design rules, tools and frameworks can all change through a **proposal**:

1. When you see a clearly better approach (better quality, reliability, speed or simplicity), keep building on the current plan and raise a short proposal: what changes, why it is better, the cost (rework, risk, still free and open-source?), and which stages and files it affects.
2. Raise a proposal on its own when it would change the current task's work; otherwise collect small ideas and list them at the end of the task.
3. Wait for my approval. After approval, update this file and the affected design doc in the same change, and record the decision with mattpocock-skills:domain-modeling.

Current stack: Python, Pydantic, LangGraph, the Google Gemini API free tier (default; each teammate uses their own free AI Studio key) with local Ollama as a backup, FFmpeg.

## Pipeline (current plan; stages may be added, removed or merged through a proposal)

1. Video analysis: transcript, speakers, voice, sound events (delivered)
2. Video understanding: episode map + tagged moments (3 passes)
3. Clip discovery: build clips with the rubric, write titles
4. Clip evaluation and ranking: independent fresh-viewer check, feedback loop to Stage 3 (max 2–3 rounds)
5. Editing planning
6. Rendering: cut, 9:16, captions (FFmpeg)
7. Human review: approve, adjust, download

Older notes may number stages differently (for example "S1 Ingest"). This list is the current one.

## Design documents

Read the one for the stage you are working on before planning. They are not imported here on purpose, to keep context small.

- Stage 1 output format and checks: `MDs/CLIX What Stage 1 must deliver.md`
- Stage 2 design, field lists and a worked example: `MDs/CLIX Stage 2 Video understanding.md`
- Stage 3 rubric v2: `MDs/Stage 3 clip-building criteria.md`
- Whole plan (Stages 1–4, Stage 3 process and clip record, Stage 4 design, research evidence): `MDs/CLIX clip discovery plan and checkpoint.md`

When documents disagree, use this order:

- Stage 1 and Stage 2 details: the dedicated documents win over `MDs/CLIX clip discovery plan and checkpoint.md` (it is older for those stages).
- Stage 3 rubric wording: `MDs/Stage 3 clip-building criteria.md` wins (for example, Hook includes "the first ~30 seconds stay engaging").
- Stage 3 process, clip record, and all of Stage 4: only `MDs/CLIX clip discovery plan and checkpoint.md` covers them.

Items marked **New** or **[Proposed]** in the design docs are suggestions. Build them, but keep them easy to change.

## Architecture rules

- **One clock.** Times are seconds (float) from the start of the episode.
- **Every item has start, end, confidence.** Use `null` when a tool gives no confidence. Never invent one.
- **The model answers with sentence IDs** (`S0412`); code converts IDs to times. Code checks every ID exists.
- **Code handles numbers; the model handles meaning.** Energy, reaction strength, silence trimming and window rules are plain code. Topics, moments, hooks and links are model calls.
- **Stage 2 describes, Stage 3 decides, Stage 4 judges.** Stage 2 never scores clip quality.
- **Stage 4 independence.** Stage 4 never sees Stage 3's scores, reasoning, rubric names or the episode map. Use a different model or prompt.
- **Allow empty answers.** Any LLM output field whose true answer may be "none" is nullable or an empty list. Forced fields make the model invent.
- **Validate all LLM output with Pydantic.** On failure, retry once, then record a stage error. Never crash the whole job.
- **One place calls models:** `app/llm.py`. Provider and model come from config or environment variables (local Ollama or a free API). No model calls anywhere else.
- **Segments are shelves, not clip boundaries.** Moments and clips use sentence IDs and may cross segment edges.

## Storage

One folder per episode. Each stage writes its own subfolder and never edits another stage's files.

```
data/episodes/<episode_id>/
├── stage1/   episode.json, transcript.json, speakers.json, voice.json, events.json   (read only)
├── stage2/   index.json, skeleton.json, entities.json, links.json, segments/SEG01.json ...
└── stage3/   clips (Clip records)
```

No single giant JSON. `index.json` files stay small; detail lives in pointer files.

## Code layout (target)

Keep any existing files and approach. Add new code here:

```
app/
├── schemas/        Pydantic models: stage1.py, stage2.py, stage3.py ...
├── stage2/         prep.py, skeleton.py, detail.py, repair.py, link.py
├── stage3/
├── llm.py          the only place that calls a model
└── graph/graph.py  LangGraph: connects stages; real work stays in normal functions
tests/              unittest tests
data/episodes/sample_001/stage1/   one real Stage 1 delivery for manual runs
```

## Commands

- Run all tests: `python -m unittest discover tests`
- Check a Stage 1 delivery (checks 1–11): `python -m app.stage2.prep data/episodes/<episode_id>` (exit code 1 on errors). Try it on the synthetic fixture: `python -m app.stage2.prep tests/fixtures/synthetic_001`
- Estimated Pass 1 size of an episode (rough until a model is chosen): `python -m app.stage2.lines data/episodes/<episode_id>`
- Model setup (once per person): make a free key in Google AI Studio, copy `.env.example` to `.env` and put the key in `.env` (git-ignored; never put a key in `.env.example`). Check it works: `python -m app.llm check`
- Run Stage 2 only: `python -m app.stage2.run data/episodes/<episode_id>`
- Run Stage 3 only (needs stage2/): `python -m app.stage3.run data/episodes/<episode_id>`
- Run the whole CURRENT pipeline (episode with stage1/ -> [score] -> Stage 3 -> edit plan -> render; then review): `python -m app.graph.pipeline data/episodes/<episode_id> [--arch scorer|direct] [--option trained] [--no-title] [--no-render]`
- Old pipeline (old Stage 2 -> old Stage 3, kept for reference): `python -m app.graph.graph data/episodes/<episode_id>`
- Stage 3 builder (top scorer windows -> clips, team plan design of 2026-12-19): `python -m app.builder.run data/episodes/<episode_id> --scores runs/scorer/trained_scores.csv [--top 10] [--no-cold-open]` -> `stage3/builder/clips.json`
- Score a NEW episode with a saved scorer (architecture 1 input): `python -m scorer_compare score --episode data/episodes/<episode_id> [--option trained|finetuned|fewshot|zeroshot]` -> `stage3/scorer/<option>_scores.csv`
- Stage 3 builder + checker (repairs, duplicates; saves every input/output under `stage3/`): `python -m app.checker.run data/episodes/<episode_id> [--scores <csv>]` (default `stage3/scorer/trained_scores.csv`). The checker uses its own model: `CLIX_CHECKER_OLLAMA_MODEL` (default setup `qwen3.5:9b`), or `CLIX_CHECKER_PROVIDER` + `CLIX_CHECKER_GEMINI_MODEL` / `CLIX_CHECKER_GROQ_MODEL`
- Stage 3 architecture 2 (an LLM reads 20-minute chunks and returns clips directly, then the same checker; no scorer): `python -m app.direct.run data/episodes/<episode_id>` -> `stage3/direct/` (same clip format as architecture 1, for comparing final clips)
- Stage 5 edit plan (play order, captions from Stage 1 word times, optional title; reads the accepted Stage 3 clips of one architecture): `python -m app.edit.run data/episodes/<episode_id> [--from scorer|direct] [--no-title]` -> `stage5/<architecture>/CLIP01.json ...`
- Stage 6 render (FFmpeg: cut pieces, 9:16, burned captions; a YouTube source downloads only the clip span, original audio): `python -m app.render.run data/episodes/<episode_id> [--from scorer|direct]` -> `stage6/<architecture>/CLIP01.mp4 ...`
- Stage 7 review page (local, standard library only; approve / reject / move start-end and re-render / export): `python -m app.review.server data/episodes/<episode_id> [--from scorer|direct]`, then open http://127.0.0.1:8765 -> `stage7/<architecture>/decisions.json`, `final/`
- Debug page (read only, standard library; every stage's input/output, scorer options and both Stage 3 architectures side by side, model prompts and answers): `python -m app.debug.server data/episodes/<episode_id> [--port 8766]`, then open http://127.0.0.1:8766
- Install: `pip install -r requirements.txt`

## How to work

1. **Plan first.** For any change touching more than one file, state the goal, the files and how it will be checked. Ask at most one question; otherwise state the assumption.
2. **Write the least code.** Reuse what exists. No new library if the standard library or an installed package does the job.
3. **Test.** `unittest` tests under `tests/`, with small synthetic inputs and known answers (for example a fake transcript with known topic boundaries). Mock every model call so tests run offline.
4. **Verify.** Run the tests and run the changed step on `data/episodes/sample_001`. Report what actually happened, not what should happen.
5. **Check the diff** for: secrets in code, unhandled API errors and rate limits, broken stage contracts, Arabic text handling.
6. **Explain simply.** The team are students. Say what changed, why, how to test it, and one question an examiner might ask. Explain new terms briefly.

## Skills

Use a skill when it materially helps the current task. Each task follows one workflow: planning, testing, debugging and review each happen once.

### Default workflow: Superpowers
- New feature, or a change touching several files: superpowers:brainstorming → superpowers:writing-plans → superpowers:executing-plans → superpowers:test-driven-development → superpowers:verification-before-completion.
- Small fix (one file, clear cause): superpowers:systematic-debugging for bugs, then superpowers:test-driven-development and superpowers:verification-before-completion.
- Brainstorming starts from the current plan in CLAUDE.md and the design docs. Ask about "Open decisions"; ideas that change the current plan go through a proposal (CLAUDE.md, "How decisions change").
- Execute plans inline with superpowers:executing-plans. Use superpowers:subagent-driven-development or superpowers:dispatching-parallel-agents only when I ask; they use far more of my usage limit.
- Ask me before creating a git worktree, merging, or pushing.

### mattpocock-skills: only for what Superpowers lacks
- mattpocock-skills:codebase-design or mattpocock-skills:improve-codebase-architecture: module boundaries and interfaces.
- mattpocock-skills:domain-modeling: the project glossary and decision records.
- mattpocock-skills:grill-me: when I ask to stress-test a design.
- mattpocock-skills:writing-for-agents: when editing CLAUDE.md or a skill.
- TDD, debugging, implementing and code review use the Superpowers versions.
- Ask me before anything that publishes to an issue tracker (to-spec, to-tickets, triage).

### Reviews: one per change
- End of a Superpowers task: superpowers:requesting-code-review; handle the feedback with superpowers:receiving-code-review.
- GitHub pull request: code-review:code-review.
- Post GitHub comments only after I approve them.

### CLIX skills
- clix-model-gateway: changing model providers or handling rate limits.
- clix-trend-context: the context stage (trends, seasonal events, audience).
- clix-dev-workflow is older than CLAUDE.md. Where they disagree (stage numbering, storage, model provider), CLAUDE.md wins.

### Outside tools
- CLIX builds its own clip pipeline with the current stack in CLAUDE.md. Vercel skills are for deploying the website only.
- Adobe and Higgsfield: only when I name them. Higgsfield spends paid credits, so confirm the cost with me first.
- Frontend and UI work: frontend-design:frontend-design.

## Arabic text

- Read and write files as UTF-8. Use `json.dump(..., ensure_ascii=False)`.
- Never transliterate or "fix" Arabic or mixed-language text.
- When comparing text, normalize first (punctuation, Arabic diacritics), but store the original.

## Decided (2026-11-28; change through a proposal)

- Provider for Stages 2–3: Google Gemini API free tier by default, so the whole team gets the same results without a GPU. Local Ollama is the backup (the only GPU is an RTX 4070 laptop, 8 GB, which fits only small models). Free-tier limits are per project and change often: code must wait and retry on HTTP 429, never crash.
- Models (decided by ammar 2026-12-19: production runs FREE on the laptop, because free online tiers allow ~20 (Gemini) / ~100 (Groq) requests a day and one episode needs ~58; settings in `.env`): everything through local Ollama on the RTX 4070 (8 GB). Builder, architecture 2, titles and scorer LLM = `gemma4:e4b`; checker = `qwen3.5:9b` (a different model, `CLIX_CHECKER_OLLAMA_MODEL`); scorer encoder = `Qwen/Qwen3-Embedding-0.6B`; fine-tuned scorer = `google/gemma-4-E2B-it`. Gemini and Groq stay available as optional providers (`CLIX_LLM_PROVIDER`, `CLIX_<ROLE>_PROVIDER`). Easy to change: they are settings.
- Pass 1 runs in window mode: a full episode does not fit in one context.

## Open decisions (ask; do not decide silently)

- Final model (Gemma 4, Gemini Flash, Jais 3 or Qwen3.8) after the answer-key test
- Window size and the long-topic rule (start around 15–20K tokens per window)
- Stage 3 rubric v3: pass mark, silence threshold, Reactions weight, cold open on every clip or weak openings only, goal and audience fit, meaning check, context inserts
- Stage 4 design details (marked [Proposed, not confirmed] in `MDs/CLIX clip discovery plan and checkpoint.md`) and its reliability tests
- A small test set of 3–5 episodes to run through the whole pipeline ([Proposed])
