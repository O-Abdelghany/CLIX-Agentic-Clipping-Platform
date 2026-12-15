# CLIX implementation overview (Stage 2)

A guide for the team: what was built, where it lives, and how the pieces fit.
Design reasons are in the design docs (`MDs/`); every choice made while building is in
[`docs/decisions.md`](decisions.md). Status: Stage 2 works end to end. It has been tested with a fake model and with the real model. Stage 3 code was removed on 2026-12-15 because its design is changing; the old version is in git history (commit `a716f0d`).

## 1. The big picture

```text
  episodes/<id>/stage1/        (from the Stage 1 team: transcript, speakers, voice, events)
            │
            ▼
  ┌─────────────────────── STAGE 2: understand the episode ───────────────────────┐
  │ prep      [code]   load the 5 files, run the 11 checks; stop if broken         │
  │ Pass 1    [model]  read the episode in windows → topic segments, threads,      │
  │                    entities; one merge call joins split topics                  │
  │ Pass 2    [model]  one call per segment → questions, moments (setup/point/      │
  │                    landing), hooks, context needs, reactions, ad flag           │
  │ repair    [model]  join a moment that a segment edge cut in two                 │
  │ signals   [code]   energy and reaction strength from the voice curve/events     │
  │ Pass 3    [model]  links: refers_to, answers, continues, sets_up                │
  └──────────────────────────── writes stage2/ (the episode map) ──────────────────┘
            │
            ▼
        Stage 3 (being redesigned): build and score clips from the episode map.
```

**[code]** steps are plain Python with exact rules. **[model]** steps call the language model
through `app/llm.py`, the only file that talks to a model. This follows the CLAUDE.md rule:
code handles numbers, the model handles meaning.

Three rules shape the whole design:
- **The model answers with sentence IDs** (`S0412`), never times. Code checks that every ID
  exists and is in the right order, then turns IDs into times.
- **Never crash the whole job.** Bad model answers are retried once. Whatever is still wrong
  is dropped and written to `errors.json`.
- **Every saved output says which model made it** (the `model` field).

## 2. Folder map

```text
CLIX Code/
├── CLAUDE.md                 rules for working on the project (read first)
├── requirements.txt          pydantic, langgraph
├── .env.example              settings template; your real key goes in .env (git-ignored)
├── MDs/                      design documents (the plan)
├── docs/
│   ├── OVERVIEW.md           this file
│   ├── decisions.md          every choice made while building, with alternatives
│   └── superpowers/          design notes and step-by-step plans for each build step
├── app/
│   ├── config.py             all tunable numbers (window size, workers...)
│   ├── llm.py                THE ONLY PLACE THAT CALLS A MODEL: Gemini API, Ollama backup,
│   │                         waits on rate limits, retries invalid answers, labels models
│   ├── text.py               text normalising for comparisons (Arabic diacritics, punctuation)
│   ├── schemas/              Pydantic formats ("what each file / answer must look like")
│   │   ├── stage1.py         the 5 Stage 1 files
│   │   └── stage2.py         Pass 1/2/3 answers + what Stage 2 saves
│   ├── stage2/
│   │   ├── prep.py           load stage1/ and run checks 1-2   (python -m app.stage2.prep)
│   │   ├── checks.py         checks 3-11 from the Stage 1 checklist
│   │   ├── report.py         the problem list used by checks and validators
│   │   ├── lines.py          "S0411|SPK1|text" lines for the model + token estimate
│   │   ├── prompts.py        the instructions sent to the model for Passes 1-3
│   │   ├── validate.py       ID and order checks on every model answer
│   │   ├── skeleton.py       Pass 1: windows, memory, merge step, SEG01.. IDs and times
│   │   ├── detail.py         Pass 2: one worker per segment, cleanup, moment IDs
│   │   ├── repair.py         edge repair of moments cut by a segment boundary
│   │   ├── signals.py        energy percentiles and reaction strength (pure numbers)
│   │   ├── link.py           Pass 3: links, fills needs_context.points_to
│   │   ├── store.py          write/read stage2/ files
│   │   └── run.py            all of Stage 2 for one episode   (python -m app.stage2.run)
│   └── graph/pipeline.py     LangGraph: Stage 2 (Stage 3 later) (python -m app.graph.pipeline)
└── tests/                    175 unittest tests; every model call is faked
    ├── helpers.py            FakeModel, a synthetic episode builder, a fixture copier
    ├── fixtures/synthetic_001/stage1/   a tiny made-up Stage 1 delivery (Arabic + English)
    └── test_*.py             one file per module (test_stage2_skeleton.py tests skeleton.py ...)
```

## 3. What each stage writes

```text
episodes/<id>/
├── stage1/  (input, never changed)
├── stage2/
│   ├── index.json          small table: segment IDs, times, titles, threads, kinds, ad flags,
│   │                       moment IDs, models_used
│   ├── skeleton.json       segments with summaries + episode summary
│   ├── entities.json       people and things mentioned again later
│   ├── links.json          refers_to / answers / continues / sets_up
│   ├── errors.json         problems (empty when all went well)
│   └── segments/SEG01.json questions, moments (with energy, reactions), references
└── stage3/  (comes back with the new Stage 3)
```

## 4. Each step in a few lines

**Prep and checks** (`prep.py`, `checks.py`). This step reads the 5 files and reports every
problem with its checklist number: missing files, bad times, unknown speakers, words outside
their sentence, and so on. Errors stop Stage 2. Warnings are only reported, for example words
with no time or a sentence possibly repeated at a chunk edge.

**Pass 1, skeleton** (`skeleton.py`). The episode is too long for one model call, so it is read
in windows of about 16K tokens. Each window ends where the text runs out. If the last topic may
continue, the model marks it "unfinished", and the next window starts again at that topic.
Notes from earlier windows are carried forward: thread names, entities and the last 3 segments.
If a topic is longer than half a window, it is closed at the window edge so the loop always
moves forward. Code fixes small boundary mistakes such as gaps or overlaps. A final merge call
joins topics split by a window edge and duplicate names ("the delivery app" = "Tawseel").

**Pass 2, detail** (`detail.py`). There is one call per segment, run 2 at a time. The model
sees the segment's lines with sound events written in, such as `[E0103 laughter: SPK1]`, plus
3 context lines on each side. It describes moments, questions, hooks, context needs and
reactions. Code checks every ID: it must exist, a moment must start inside the segment, parts
must be in order, and answers must come after questions. Code then adds IDs like `SEG11-M01`
and times.

**Edge repair** (`repair.py`). When a moment is marked "cut at end" in one segment and "cut at
start" in the next, one extra call reads the joined lines. The new moment replaces the two
halves.

**Signals** (`signals.py`). Energy is reported as a percentile against the speaker's own voice,
so a quiet speaker is not penalised. Reaction strength is a percentile against the same
speaker's earlier reactions. It is `null` when there is too little data, never invented.

**Pass 3, links** (`link.py`). This pass resolves what Pass 2 could not see, for example
"that company with the motorbike" pointing back to S0041. Code proposes "continues" pairs from
shared thread names, checks the direction of every link, and fills `points_to`.

**Model gateway** (`llm.py`). The default is Google's Gemini API free tier with
`gemma-4-26b-a4b-it`. It waits and retries on "too many requests" or "busy". It asks once more
when an answer is not valid. When the daily free quota ends, local Ollama (`gemma4:e4b`) takes
over for the rest of the run, and a console line says so. Settings come from `.env`.

## 5. How to run

```powershell
pip install -r requirements.txt
python -m unittest discover tests                    # all tests, offline
python -m app.llm check                              # does my key / backup work?
python -m app.stage2.prep episodes/<id>         # check a Stage 1 delivery
python -m app.graph.pipeline episodes/<id>         # Stage 2 (through LangGraph)
```

One 2-hour episode needs about 40 model requests for Stage 2 (Pass 1 ≈ 5 windows + merge, Pass 2 ≈ 30 segments, Pass 3 ≈ 1).

## 6. How the code is tested

- Every model call is faked (`tests/helpers.py: FakeModel`), so tests run offline in a few
  seconds and give the same result every time.
- Tests build small episodes with known answers, then break one thing per test: an unknown
  ID, a gap between segments, an ad inside a moment, the quota running out. Each test checks
  that the code reacts correctly.
- After each part, a fresh reviewer read the whole change, and every real problem it found was
  fixed with a test that failed first.

## 7. Questions an examiner might ask

- Why does the model answer with sentence IDs instead of times? (Models are unreliable with
  numbers. IDs can be checked exactly, and code turns them into exact times.)
- Why three passes instead of one prompt? (A 2-hour episode does not fit one context window,
  and cutting it into pieces loses the links between parts. So the passes build an overview
  first, then add detail, then reconnect.)
- Why are energy and reactions computed in code? (They are numbers from Stage 1 signals. Code
  is exact and repeatable; a model would guess.)
- How do you stop the model from inventing things? (Empty answers are allowed, every ID is
  checked, and broken items are dropped and logged instead of being "fixed" by guessing.)
- Why will Stage 4 use a different model? (A model tends to approve its own work. Each clip
  records which model scored it, so Stage 4 can make sure it uses a different one.)
