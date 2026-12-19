# CLIX team context: the current plan and decisions

**For Claude:** this file is the team's shared memory. It says what CLIX is, what the team has
already decided (and why), where the work stands, and how to work with us. ammar keeps it up to date.
- Treat it as the **current plan**. Where `CLAUDE.md`, `docs/plan.md` or `docs/HANDOFF.md` disagree
  with this file about Stages 2–4, the data work or the evaluation, **this file wins** (it is newer).
  For Stage 0/1 details, those files are still the reference.
- Don't re-open a decision marked **DECIDED** unless the teammate asks. Ideas that would change one go
  to ammar as a short proposal (see "How decisions change").

Last updated: 2026-12-19.

---

## 1. What CLIX is

CLIX turns long podcast episodes (Egyptian Arabic–English code-switching, plus English) into short
clips for Reels, TikTok and Shorts. Graduation project, team of 6 students, **no budget**: free or
open-source tools only. Warn before suggesting anything paid.

**Main goal (DECIDED):** *powerful* clips, the kind human clippers choose, not "viral" clips.
*Why:* virality depends on luck, timing and the account's followers; what clippers pick is a cleaner
signal of "this moment is good". Views and likes are kept as an extra signal only.

**Run-time fact:** on a new episode CLIX gets **only the raw video**. No "most replayed" graph and no
existing clips. Those exist only for *past* episodes, so they are used for training and testing only.

---

## 2. The pipeline (current plan)

```
Stage 1  Video analysis   transcript, speakers, voice curve, sound events   (built: app/stage1)
Stage 2  Episode memory   topic map + moments + links (3 model passes)      (built, now OPTIONAL)
Stage 3  Clip finding     2 architectures, same checker (see below)         (built, fakes only)
Stage 5  Editing planning play order, captions from word times, title      (built, fakes only)
Stage 6  Rendering        FFmpeg cut, 9:16 blurred background, captions     (built)
Stage 7  Human review     local page: approve, reject, move start/end       (built)
```
The old Stage 4 ("evaluation and ranking") is folded into the checker inside Stage 3.

**Where the code is (2026-12-19):** everything after Stage 1 lives on the branch
`ammar/handoff-2026-12-19` (its own git history, separate from `main`). Start with `HANDOFF.md`
at the root of this repo: how to set up, what runs, known problems and the next step.

### Stage 3 design (DECIDED 2026-12-16)

1. **Candidate finder (scorer).** Slides **60 s windows, every 15 s**, over the Stage 1 output and
   scores each window; neighbouring high windows merge into one candidate ("propose, then classify",
   like R-CNN). **Three options are compared (DECIDED 2026-12-18)**, all fed **only Stage 1 output**,
   with **random picks as the floor**, on the same test episodes with the existing `scorer_eval/` code:
   - **Trained:** a small trained / fine-tuned model that learned from real clippers' choices.
   - **Few-shot LLM:** a prompted LLM with examples, taken **only from training episodes**.
   - **Zero-shot LLM:** the same prompted LLM with no examples.

   *Why only three, and so different:* ammar wants options that differ clearly, not many similar
   variants; the comparison shows what training and examples add, which is the project's main result.
   *Why Stage 1 only:* it is the one input every option and every new episode has.
   A per-second scorer (U-Net-like) is a possible later experiment, not the first build.
2. **Builder (DECIDED 2026-12-19).** Turns one top window from the scorer into one clip:
   - **Input:** the window (and its score) + the Stage 1 sentences from about 2–3 min before to
     2–3 min after it, numbered (`S0101`...). **No Stage 2** in the first version (compared later).
   - **Step 1, one model call:** returns the **start and end sentence IDs together** for the best
     clip in that range (or none). The rubric rules are in the prompt: full sentences, complete Q&A,
     no ads, needed context, trims, optional cold open.
   - **Step 2, optional separate model call:** a hook / cold-open line (a stronger sentence to put
     first), or none.
   - **Step 3, code:** trim edge silences/fillers, then hard-rule checks (IDs exist and are in range,
     starts/ends on full sentences, length 30 s – 3 min, no question cut off). *Kept for now; can be
     removed later if they cause trouble.*
   - **Output:** a clip record: start, end, cold-open sentence or null, source window + score.
   - **Swappable:** the "pick start and end" step sits behind one small interface, so a trained
     start/end model (one model, a start head + an end head) can replace the LLM later without
     changing the rest.
3. **Checker.** Independent pass/fail checks: code for measurable rules, a *different* model for
   meaning ("does this make sense to a stranger who sees only the clip?"). Max 2 repair rounds, then
   remove duplicates. *Why a different model:* a model tends to approve its own work, and research
   shows LLMs can't reliably fix themselves without outside feedback.

### Decisions of 2026-12-19 (DECIDED)

- **Four scorer options, plus random as the floor** (replaces the three above): zero-shot LLM,
  few-shot LLM (examples only from training episodes), an ML classifier (frozen text encoder +
  Stage 1 numbers + a small trained head), and a **small LLM fine-tuned with LoRA** to answer yes/no
  per window (the Rhapsody recipe, arXiv 2505.19429). *Why:* four clearly different ways, from no
  training to full fine-tuning, show what each step of training adds.
- **Two Stage 3 architectures, compared on the final clips.** Architecture 1: scorer → builder →
  checker. Architecture 2 ("direct"): an LLM reads the episode in 20-minute chunks (3-min overlap)
  and returns clips directly, then the **same checker**. Both write the same clip format. *Why:* the
  goal is the strongest result, not a favourite architecture.
- **Models: everything runs free on the laptop** (RTX 4070, 8 GB) through local Ollama. *Why:* free
  online tiers allow only ~20 (Gemini) / ~100 (Groq) requests a day, and one episode needs ~58.
  All settings live in `.env` (see `.env.example`).

  | Job | Model |
  |---|---|
  | Builder, architecture 2, titles, LLM scorer | Ollama `gemma4:e4b` |
  | Checker (a different model from the builder) | Ollama `qwen3.5:9b` (8K context) |
  | ML classifier encoder | `Qwen/Qwen3-Embedding-0.6B` (was bge-m3) |
  | Fine-tuned scorer | `google/gemma-4-E2B-it` + LoRA (better Egyptian Arabic than small Qwen) |
  | Optional online, small tests only | Gemini `gemini-4-hydrogen`, Groq `qwen/qwen3.8-27b` |

- **Two test episodes** for the first real end-to-end run (neither is in the dataset or the Stage 1
  training set): Ma3 Kamel E7tiaty `mj6zCLkkIiI` (Walid El-Mogazy, 82 min) and Waie `ZGyswgp9Kc8`
  (Waie 85, 91 min). Both have YouTube "most replayed" graphs to compare against. Stage 1 is done
  for both (2026-12-19).
- **Closed stages are cached and reused.** When a stage finishes, its output is recorded in
  `closed.json`; the pipeline skips it and reuses the files, and the stage's command refuses to
  overwrite it. *Why:* later changes to one stage must not re-run (and re-pay for) finished stages.
- **Debug page** (`python -m app.debug.server <episode>`): read-only local page that shows every
  stage's input and output, the scorer options and both architectures side by side, and every prompt
  and model answer. Use it to check results before changing code.

**Stage 2's role (DECIDED):** optional "episode memory" for the builder. The **first experiment runs
without Stage 2**; later we compare with vs without. *Why:* Stage 2 is slow and the scorer does not
need it, so we first prove the core idea, then measure whether Stage 2 helps.

The old Stage 3 (an LLM scoring clips with the rubric) was **removed from GitHub** (PR #4) because of
this redesign. Ignore older docs that describe it as the plan.

### Evaluation (DECIDED)

- Final results must be **computable metrics**: not human ratings, not an AI judge alone.
  *Why:* examiners can repeat them, and they can't be argued with.
- **Main:** YouTube "Most replayed" heatmaps of held-out past episodes: replay hit@1, precision@k,
  rank correlation (Spearman, Kendall), always against a random baseline.
- **Second:** clipper metrics: did our top picks match moments real clippers chose (hit@1,
  precision@k, recall@k)?
- **Craft:** pass rate of the code checks.
- The evaluation code is written (`scorer_eval/`, on the branch `ammar/handoff-2026-12-19`). Its
  thresholds are first guesses, not yet discussed.

---

## 3. Current goal: the data and setup for the trained scorer

### Data idea (DECIDED)

Real clippers already chose the good moments, so:
1. Collect published clips of each podcast (**TikTok first**, then YouTube Shorts, Instagram) from
   **any** account: official, network, fan clippers.
2. Find each clip's **source episode and exact second** by **audio fingerprint**. No transcript, no AI.
   *Why:* fast on a normal CPU and exact. Proof test on Podcast 360: 33 clips / 20 moments, 0 wrong,
   ~2 s per clip.
3. Run Stage 1 on the **whole episode** (DECIDED 2026-12-18; see below).
4. Cut each episode into 60 s windows every 15 s and label them: mostly covers a clip → **1**;
   touches no clip → **0**; partial overlap → dropped. ~1:3 positive:negative balance at training
   time (all 0s are kept on disk).
5. A moment clipped by several accounts gets a **higher weight**; one clipper is enough for a 1.

**Stage 1 on whole episodes (DECIDED 2026-12-18).** *Why:* the 15-minute sections around clips
already covered ~87% of the episode time on Ma3 Kamel, so cutting saves little; whole episodes are
simpler and give the model real "ordinary" parts as negatives. The "mixed" mode (sections + random
parts) stays only as a fallback if Stage 1 is too slow. Ma3 Kamel + Waie = 40 episodes, about 60 hours.

### Clip filter rules (DECIDED)

- Each continuous matched piece of **30 s – 3 min** counts as a clip; compilations split into pieces.
- **Dropped:** teasers/promos (short stitched lines), copies of the episode's opening trailer,
  full re-uploads, reaction videos. *Why:* they aren't a clipper choosing one moment.
- Same moment on several platforms/accounts = one moment; the number of uploaders is kept.

### Podcasts and who collects (DECIDED)

Egyptian and Arab-world podcasts first; English only if we need more data. Picked by **clip
quality**, sit-down format, full episodes free on YouTube (or public RSS audio).

| Collector | Podcasts |
|---|---|
| ammar | Ma3 Kamel E7tiaty (Mohammed Abdelaty), Waie |
| Seif | ABtalks (Arabic episodes only), عقلية / Moneim |
| Omar | Fahem, Fnjan |
| Backups | Petroly, Goal Cast, Men Only |

Dropped: Podcast 360 (weak clips), Big Time (episodes only on Shahid), Excellent Saturday (reaction
show), Kabbarny / TPP (clips ~1K views). Per podcast: the 20 most-viewed episodes + 5 ordinary ones
that have some clips (so the model also sees normal episodes). **Fan/clipper pages are core**: aim
for ≥ 3 per podcast.

### The data kit (`data_kit/` in this repo)

- **Everything until the dataset is ready runs on each collector's own PC through their own Claude
  Code** (DECIDED 2026-12-18). *Why:* YouTube blocks cloud machines, and the work is split by podcast.
- `data_kit/CLAUDE.md` has the exact steps and hard rules. Start Claude **inside `data_kit/`** for
  collection work. **Don't edit `kit/match.py`, `run_test.py`, `spotcheck.py`, thresholds or the
  output format**: everyone must collect the same way. Bugs go to ammar.
- Current version: see `data_kit/VERSION`. After `git pull`, run
  `python collect.py upgrade my_config.json`: it re-runs **only** the steps an older version made
  (listed in `data_kit/CHANGELOG.md`) and keeps your spot-check answers.
- Output: one file per podcast, `output/share/<person>__<podcast>.json`, sent to ammar, who merges
  them with `merge.py`.
- Coming next into the same kit: running Stage 1 on the episodes and building the window table.

### Status and next steps (updated 2026-12-19; discuss ONE step at a time)

- **2026-12-19:** the whole path after Stage 1 is built as architecture and tested with fake models
  (327 tests). **Now:** the first real run on the two test episodes (scores for every option →
  architecture 1 and 2 → debug page). Exact next step and known problems: `HANDOFF.md`.

- **Stage 1 data processing is PAUSED** (DECIDED 2026-12-18). The Groq free limit (about 8 hours of
  audio per day per key) stalled ammar's run at 16 of 40 episodes (all Ma3 Kamel, 0 failures). Don't add extra keys to push it
  through now; it resumes later.
- **Now:** set up the scorer comparison above on the data we already have (window table from the
  finished Stage 1 episodes, `scorer_eval/` for results).
- **The trained setup must take more data later and retrain with one command.** More clips and
  Stage 1 output will keep arriving from Seif's and Omar's PCs (with their own keys).
- **After the scorer setup step:** collection and training keep running on the side with the team's
  own resources, and the main work moves on to the rest of the pipeline (what comes after the scorer).
- **Seif and Omar: ask only where really needed.** This way of working is not comfortable for them,
  so inbox tasks go to them only when their PC or their part is truly required.

The root `CLAUDE.md` "Build order" (Stage 2 Pass 1 next, then the rubric Stages 3+4) and any older
"current step: Stage 2 Pass 1/2/3" text are **superseded** by this section.

### Parked or still open

- **DECIDED (2026-12-18):** scorer architecture starts as propose-then-classify on 60 s windows
  every 15 s (see Stage 3 design). Which exact small model to train is chosen in the scorer setup step.
- **PROPOSAL to Seif (his file, `app/stage1/sound_events.py`):** count the whole laugh family
  (Laughter, Giggle, Snicker, Belly laugh, Chuckle) with threshold **0.15**. ammar checked it by ear
  and approved it. *Why:* real Stage 1 output was missing laughs, and most clipped moments have
  laughter. Seif decides how to apply it.
- **LATER OPTION (Stage 3 builder):** a small **trained start/end model** (one model, start head +
  end head) that picks the first and last sentence of a clip, learned from where real clippers cut
  (matched clip times + Stage 1 sentences). It would replace only the builder's Step 1; the builder
  is built so this swap changes nothing else. *Why:* clippers' boundaries are real labels we already
  collect, and a trained model is easier to measure than an LLM's guess.
- **PARKED (for the end): Stage 4 "virality judge".** A model trained on general Arabic clips (any
  type, not only podcasts), labelled by views compared with the account's usual views. Whole accounts
  are collected so flops are included, not only hits. It would also rank Stage 3's candidates, and
  could serve as optional pre-training. *Why parked:* the main goal is powerful clips; virality is a
  bonus, so it comes after the core works.
- **OPEN:** splitting train/val/test by episode is unbalanced (one Kamel episode has 63 of 206
  moments); whether to balance the split by moment count.
- **DECIDED (2026-12-19):** builder `gemma4:e4b`, checker `qwen3.5:9b`, both local on Ollama (see
  "Decisions of 2026-12-19").
- **OPEN:** the numbers in the dataset builder and evaluation code (overlap 0.8, weights,
  replay-peak threshold, top-20% peaks) are first guesses.

---

## 4. Stage 2 (built earlier, for reference)

Three model passes: Pass 1 topic skeleton read in **windows** (a whole episode never fits one
context), Pass 2 detail per segment (moments, questions, hooks, reactions), Pass 3 links between
parts. Code converts sentence IDs to times. Works end to end on test data. Known issue: too slow,
mostly hidden "thinking" in the model; target 10–12 min per episode (turning thinking off for Ollama
is a known fix).

Models: default is a **free API** (works for every teammate); local **Ollama `gemma4:e4b`** is the
backup. "Best available model, changeable later."

---

## 5. Architecture rules (all CLIX code)

- **One clock:** times are float seconds from the episode start.
- Every item has start, end, confidence; `null` when a tool gives no confidence. Never invent one.
- **The model answers with sentence IDs** (`S0412`), never times; code checks every ID exists.
  *Why:* models are unreliable with numbers; IDs can be checked exactly.
- **Code handles numbers, the model handles meaning.**
- Allow empty answers (nullable fields / empty lists) so the model never has to invent.
- Validate all model output with Pydantic; retry once, then log a stage error. Never crash the job.
- **Only `app/llm.py` calls a model.** Provider and model come from config / env.
- Storage: one folder per episode; each stage writes only its own subfolder. No giant JSON files.
- **Arabic:** UTF-8, `json.dump(..., ensure_ascii=False)`, never transliterate or "fix" Arabic;
  normalize only for comparisons and keep the original.
- **Every YouTube download must request the ORIGINAL audio track.** YouTube sometimes serves
  AI-dubbed audio, which breaks matching and Stage 1.
- Stack: Python, Pydantic, LangGraph, FFmpeg, Ollama or a free API. No new library when the standard
  library or an installed package does the job.

---

## 6. Team repo and ownership

- Stage 0/1, `app/agents`, `app/graph/graph.py`, the website and the root `CLAUDE.md` belong to
  their teammates. Stage 2 code and `data_kit/` were written by ammar.
- **Never change another teammate's code unless it is essential, and discuss it with its owner
  and ammar first.**
- Ask before committing, merging, pushing, or posting on GitHub.

---

## 7. Team channel (ammar ↔ each teammate's Claude)

The repo is the link between ammar's planning and each teammate's Claude Code. ammar writes tasks in
`team/inbox/<person>.md`; the teammate's Claude reads its inbox at the start of each session, does
the tasks with the teammate, and reports in `team/reports/<person>.md`, with finished data in
`team/results/`, pushed on the branch `team-<person>`. Full protocol: `team/README.md`.

**One plan for everyone (DECIDED 2026-12-18):** this file is the team's single plan. Every
teammate's Claude follows it and the rules here; nobody works from a different plan. A teammate who
wants a change to shared things (this plan, another person's part, the data format, the kit's
matching code) writes it as a proposal in their report, and ammar decides. Small changes and local
decisions inside a teammate's **own part** are allowed, but each one is logged as a dated
"Decisions & changes" entry in their report (what, why, files, branch/commit) and pushed with the work. *Why:* the data from all
collectors must be comparable, and the final experiment only holds if everyone built it the same way.

Folders and machines can differ per person (example paths like `D:\clix_data` are only examples).
Omar works from his own project folder on his PC ("Fierce") and pushes with local git under his own
GitHub account.

---

## 8. How to work with us (for Claude)

- Teammates may write in **Egyptian Arabic**. **Always reply in English**, simple and short.
- **One step at a time.** Keep the full plan in mind but don't detail later steps. If the teammate
  suggests something for a later step, say so and park it.
- Discuss before building: understand the problem → look at evidence / papers → agree a plan →
  then code. Don't jump to long written proposals.
- Explain simply: one idea at a time, define new terms, one running example. Students must be able
  to explain the work to an examiner.
- Plan first for changes touching several files; write the least code; test with `unittest` (fake
  every model call); report what actually happened, not what should happen.
- Use web search for anything that may have changed (tools, APIs, model names).

### How decisions change

Everything here is the current plan, not frozen. When you see a clearly better approach, keep
building on the current plan and raise a short **proposal to ammar**: what changes, why it is
better, the cost (rework, risk, still free?), and what it affects. After ammar approves, he updates
this file and everyone's Claude gets it on the next `git pull`.
