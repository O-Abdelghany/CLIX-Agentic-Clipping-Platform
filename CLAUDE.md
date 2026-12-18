# CLIX — context for Claude Code

Read this first in every session. Full plan: `docs/plan.md`.

Current team plan and decisions (newer than this file for Stages 2-4 and the data work):
@docs/CLIX_TEAM_CONTEXT.md
Tasks from ammar and how to report back:
@team/README.md

## What CLIX is
Graduation project (Misr International University, team of 6, no budget).
CLIX turns long videos (podcasts first, Egyptian Arabic–English code-switching)
into short clips for Reels/TikTok/Shorts. Input is preferably a YouTube link;
file upload is a backup. The creator reviews and approves clips before export.

## Rules
- Only free or open-source tools. Warn before suggesting anything paid.
- Explain changes in simple English; the team are students learning as they build.
  Explain new terms briefly. Say what changed, why, how to test it, and one
  question an examiner might ask.
- Keep the team's existing approach; write the least code that works.
- Never put keys in code. `.env` stays in `.gitignore`.
- Don't commit unless asked; the team reviews first.
- Never invent facts, APIs or results. If unsure, say so and check.

## Target architecture (agreed 27 Nov 2026: Stage 0 + 7 stages)
```
S0 Ingest            YouTube link -> audio -> episodes/<id>/          (not built)
S1 Video Analysis    5 files: episode, transcript, speakers, voice, events   (BUILT: app/stage1)
S2 Video Understanding  3 passes -> segments, threads, entities, links, moments (design doc ready)
S3 Clip Discovery    propose start/end on sentence IDs; window rules (full sentences, Q->A, no ads)
S4 Evaluation & Ranking  rubric scores + ranking; feedback loop back to S3
S5 Editing Planning  edit_plan.json per clip (crop, captions, framing, cuts, silence trims)
S6 Rendering         FFmpeg executes the plan + automatic QA
S7 Human Review      accept / reject / modify
```
- Each stage writes to `episodes/<episode_id>/stage<N>/`. The CLIX Test Bench
  artifact (https://claude.ai/artifact/9htgyye5qCFjgWQ2emyAP6) opens that folder
  and shows every stage; a stage with no custom view shows its raw JSON.
- LangGraph runs the stages in fixed order (no file-extension routing).
- FastAPI backend later: `POST /jobs` (link), `GET /jobs/{id}`.
- Each stage only ADDS its own files; never rewrites another stage's output.
- Times are float seconds from the start of the source video; later stages
  refer to sentences by ID (S0001), code converts IDs to times.
- S4 must judge independently of S3 (different prompt or model).
- LLM output is parsed as JSON and validated; retry once, then record a stage error.
- Stage design docs (Claude Docs): Stage 1 https://claude.ai/artifact/4AQtdaqCmb2VdhEGFyGVvm ,
  Stage 2 https://claude.ai/artifact/L9H56N11s7HBFgaYWXJeyV , rubric https://claude.ai/artifact/4chPuLLiD52qTM2U9UCmRU
  (rubric section B now belongs to S4; section A window rules to S3).

## Clip rubric (v2, agreed)
- A (hard rules): sentence boundaries, question-answer completeness, no ads.
  Long silence is trimmed, not a reason to reject.
- B (scored): hook (first ~30 s must engage), self-contained, value given,
  complete moment (story/joke/advice/opinion/debate/fact), title match,
  delivery energy, reactions (weighted double).
  Core = hook, self-contained, value, complete moment. Boosters = energy, reactions.
- C: track questions and answers; hook-first structure; title written in S4,
  only checked in S5. No fixed length (good clips can run 2-7 min).

## Existing code to keep
- `app/preprocessing/pitch.py` + `tests/test_pitch.py`: solid and tested.
  Pitch variation is a delivery measurement, NOT an engagement/emotion score.
- LangGraph + Groq setup in `app/graph/`.

## Known issues
- `requirements.txt`: `langchain-` should be `langchain-groq`; missing
  `python-dotenv`, `numpy`; will need `yt-dlp`, `fastapi`, `uvicorn`.
- `pitch_*.json` result files clutter the root; move to `results/` (gitignored).
- A `.env` file was committed in the past (commit 6d47a59 deleted it, but it is
  still in Git history). Rotate the Groq API key if that file held a real key.

## Important facts (checked Nov 2026)
- yt-dlp works from home internet but YouTube blocks datacenter/cloud IPs
  ("Sign in to confirm you're not a bot"). Run the backend locally for the demo.
- Download audio only for analysis; download only chosen segments for render
  (`yt-dlp --download-sections`).
- Groq Whisper free tier: 20 req/min, 2,000/day, 7,200 audio s/hour,
  28,800 audio s/day, 25 MB per file. Confirm word timestamps work early.
- Legal answer for examiners: demo only on videos we have permission for;
  real product = creator's own channel or upload.

## Build order (where we are)
1. [DONE] Stage 1 writer + checker (app/stage1/build.py, validate.py).
1b. [DONE 2026-11-28, real runs pass: 0 fails; speakers still need HF_TOKEN] Stage 0 ingest (app/stage0/ingest.py) + Groq whisper-large-v3
   transcription with chunks/cache (app/stage1/transcribe.py) + optional speakers (pyannote
   community-1, app/stage1/speakers.py) + laughter/music (PANNs, app/stage1/sound_events.py).
   One command: `python -m app.run --file <video> --id <name> [--start S --length L] [--language ar|auto] [--prompt mixed|none]`.
   Offline tests: `python -m unittest tests.test_stage0_1_tools tests.test_stage1`.
   Defaults: Egyptian/mixed podcasts -> `--language auto --prompt mixed` (best of 4 settings tested:
   real code-switching, no prompt leakage). English-only -> `--language en --prompt none`.
   Windows runners: run_stage1_test.bat (compare settings), run_stage1_full.bat (all tools on, uses Groq cache).
   PANNs files are fetched by sound_events.ensure_panns_files() (Windows has no wget).
   Claude's device shell cannot reach Groq/YouTube/Hugging Face: real runs happen in the team's own Python.
   Next action: run the 3-setting Arabic test on 5 min of She's Next and pick the best by ear.
2. [NEXT after the Arabic test] Stage 2 Understanding (Pass 1 first).
3. Stages 3 + 4: ranked clips as JSON with topics (criteria table in the build plan doc https://claude.ai/artifact/SVsXMgxYjeenktfWnvjERL).
4. S3 + S4 with the loop.
5. S5 edit plan + S6 render.
6. S7 review page; polish; saved backup demo job; examiner Q&A practice.

## Project Map
`python scripts/make_map.py` scans the repo (imports, entry points, outside tools,
health check) and writes `docs/project_map.json`. Open it in the CLIX Project Map
artifact (https://claude.ai/artifact/PNtirnj1aJQrBzRbAG42rZ) with "Open newer map".
When a file's job changes, update its plain-English line in DESCRIPTIONS in that script.

## Website (3D landing page)
`website/` holds the CLIX landing page: a procedural three.js film reel (no model files),
scroll-driven camera (`CUES` in `website/js/page.js`), and the CLIX logo set in `website/brand/`.
Live preview artifact: https://claude.ai/artifact/D3KqMcsgh5MbtYWJMtC5P4
Run locally with `python -m http.server` inside `website/`. Next step: port into Next.js
(keep `js/engine.js` unchanged, mount it in a client component behind the sections).

## Skills in this repo
`.claude/skills/`: clix-dev-workflow (how to make any change),
clix-model-gateway (OmniRoute), clix-trend-context (Firecrawl / S3 context).
Recommended plugins: Superpowers, Ponytail, Floorplan, Open Code Review.
