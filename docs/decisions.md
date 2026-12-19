# CLIX decision log

Decisions made while building, for the team to review. ammar asked (2026-11-28) to "choose the best" for open decisions and discuss afterwards.
Each entry: the decision, the alternatives, why, and where to change it. Numbers live in `app/config.py` unless noted, so changing one is a one-line edit.

Status: **Decided by ammar** or **Claude's call (to review)**.

## Provider and model

1. **Gemini API free tier by default, Ollama backup.** Decided by ammar. Alternatives: Groq (8K tokens/min too small for a window), OpenRouter (50 free requests/day), Cerebras (free tier ended). Change: `.env`.
2. **Starting model `gemma-4-26b-a4b-it` (Gemma 4, 26B mixture-of-experts).** Claude's call. First choice was `gemma-4-31b-it`, but on 2026-11-28 the free tier answered "high demand" (HTTP 503) to every request bigger than a few lines, while the 26B model answered. Same family, open, in the candidate list. `gemini-3.5-flash-lite` also worked; `gemini-3.8-flash` was busy too. Final pick after the answer-key test. Change: `CLIX_GEMINI_MODEL` in `.env`.
3. **Plain HTTP with the standard library, no SDK.** Claude's call. Two POST requests do not need two new packages.

## Stage 2

4. **Pass 1 in window mode.** Decided by ammar.
5. **Token estimate = characters ÷ 2.** Claude's call. Measured on the test episode: the real Gemma count was 127 tokens for 266 characters (2.1 characters per token); the first guess (÷3) undercounted by 40%. Mixed Arabic is token-heavy. Change: `CHARS_PER_TOKEN`.
6. **Window size 16,000 tokens of transcript.** Claude's call. The design doc says start at 15–20K; Gemma 4's context is far larger, but smaller windows give better segment boundaries and stay under free-tier tokens-per-minute limits. Change: `PASS1_WINDOW_TOKENS`.
7. **Long-topic rule: half a window.** From the design doc. If the unfinished segment is longer than half a window, it is closed at the window edge so the loop always moves forward. Change: `LONG_TOPIC_FRACTION`.
8. **Merge step returns three small lists** (neighbor segments to join, thread name aliases, entity aliases) and code applies them. Claude's call: the model never rewrites the segment list itself, so it cannot lose or invent sentences.
9. **Pass 2 context: 3 sentences before and after a segment.** Claude's call ("a few" in the doc). Change: `PASS2_CONTEXT_SENTENCES`.
10. **Pass 2 workers: 2 at a time.** Claude's call. Free-tier per-minute limits are low; more workers mostly cause waits. Change: `PASS2_WORKERS`.
11. **When a model answer has IDs that do not exist or break order rules:** ask once more, showing the problems; if still wrong, drop only the broken items and record a stage error. Claude's call. Follows "retry once, then record a stage error, never crash".
12. **Energy = percentile against the speaker's own voice points** (loudness and speaking speed averaged). The moment's main speaker is the one with the most speaking time in it. Peak = the highest single point. Claude's call; the doc fixes the idea (percentiles vs the speaker's usual voice) but not the formula.
13. **Reaction strength = percentile of this reaction's length among the same speaker's reactions of the same type**; `null` when the speaker has fewer than 3 such events. Claude's call: "compared with the speaker's usual behaviour" without inventing a number when there is too little data.
14. **Edge repair** re-runs Pass 2 on the joined sentences of the two halves (plus context) and keeps the new moment that covers the cut. If only one side marked the cut, the repair uses the flagged moment plus the neighboring segment. From the design doc.
15. **Pass 3 resolves every reference, not lazily.** Claude's call: about 1–2 calls per episode; lazy mode saves little and complicates Stage 3.

## Stage 3

16. **Pre-ranking in code, then the model scores at most 20 candidates per episode.** Claude's call. Scoring every moment (often 100+) would use the whole free daily quota. The code pre-score uses only Stage 2 hints: complete, landing present, a usable hook candidate, value present, reactions count, energy peak. Change: `STAGE3_MAX_CANDIDATES`.
17. **Silence and music trim: anything longer than 1.0 s is cut down to 0.3 s.** Claude's call (open decision "silence threshold"). Keeps short pauses for joke timing; cuts dead air. Change: `TRIM_MIN_SECONDS`, `TRIM_KEEP_SECONDS`.
18. **Context extension: follow `needs_context` links back at most 20 s.** Claude's call. Farther back would make a different clip; the Self-contained score and the title must handle it instead (matches the worked example). Change: `MAX_CONTEXT_EXTENSION_SECONDS`.
19. **Ads: a candidate that overlaps an ad segment is shrunk to the side without the ad if the moment still fits; otherwise rejected.** Claude's call; window rule A3 says "no ad reads".
20. **Pass mark: every core criterion ≥ 3 out of 5.** Claude's call (open decision). A clip with one weak core area fails, matching "the clip fails if these score low".
21. **Reactions count double.** From the rubric ("a starting guess"). Total = 4 core + energy + 2 × reactions (max 35). Change: `REACTIONS_WEIGHT`.
22. **Cold open only when the natural opening is weak** (the model's opening hook score < 3) **and** a hook candidate exists that makes sense alone and does not give away the answer. Claude's call, following the rubric's suggestion.
23. **Scoring is one model call per candidate** that returns the six scores with evidence, the title, and the cold-open choice. Claude's call: fewer calls on the free tier; code checks every ID and the cold-open rules.
24. **Stage 3 keeps every clip it scored**, marked pass or fail, sorted by total. Stage 4 does the final ranking. Revision with Stage 4 feedback is supported (`feedback` argument) but Stage 4 itself is not built yet.

27. **Pass 1 boundary mistakes are fixed in code, not with another model call,** when every ID exists (gaps closed, overlaps trimmed, each segment keeps its start). Only unknown IDs trigger a retry. Claude's call: saves free-tier requests; code handles numbers, the model handles meaning.
28. **Titles are written in the language most of the clip is spoken in** (usually Egyptian Arabic). Summaries and Stage 2 titles are in English so the whole team can read and debug them. Claude's call.

29. **When the free quota runs out, the job stops** (a "quota" stage error) instead of sending more requests that will fail. Stage 3 keeps the clips it already built. Run again when the quota resets.
30. **A clip that starts mid-answer is moved back to its question only if the question is at most 60 s earlier;** otherwise it keeps its start and gets a flag for scoring. Claude's call: rule C1 says check that it still makes sense, not always rewind.
31. **The merge step never joins an ad segment with a content segment.**
32. **Retries can stack:** the model gateway retries once when the answer is not valid JSON, and each pass retries once when IDs are wrong, so one window or segment can take up to 4 requests in the worst case.

33. **Local backup model `gemma4:e4b` through Ollama** (small Gemma 4, about 6–7 GB download; fits an 8 GB laptop GPU with some CPU help). Claude's call: same family as the main model, so answers stay consistent when it takes over. `qwen3.5:4b` is a fine alternative. Change: `CLIX_OLLAMA_MODEL`.
34. **Takeover rule:** when Gemini says the daily free quota is used up, the rest of the run goes to Ollama (one console line says so). For a temporary "busy" that does not clear after the waits, only that request goes to Ollama. If Ollama is not reachable either, the job stops with a "quota" error.
35. **Every saved output is labelled with the model that made it** (`model` on segments, segment files, moments and clips; `models_used` in stage2/index.json; `model` per clip in stage3/index.json). Stage 4 can use this to make sure it judges with a different model.

36. **Matched to the real Stage 1 output (team repo, 2026-11-29):** voice measurements may be `null` (pitch cannot be measured on seconds with no voiced sound; about 30–45% of points), and an item with no length (start == end, single Whisper words) is a warning, not an error, the same as the Stage 1 team's own check. All six episodes in the team repo now pass our checks.

37. **Gemma 4 thinking set to "minimal".** Measured on a real episode segment: by default Gemma 4 wrote 6,515 hidden "thinking" tokens and took 147 s for one Pass 2 answer; with `thinkingLevel: minimal` it took 12 s with the same answer format. Stage 2 on a 5-minute episode had taken 23 minutes. Gemini requests now time out after 180 s (then the backup takes over for that request); Ollama keeps 900 s. Change: `CLIX_GEMINI_THINKING`, `CLIX_GEMINI_TIMEOUT`. The answer-key test should check that minimal thinking does not lower quality.

38. **A one-sentence clip cannot pass "Complete moment"** (code caps it at 2). Found on a real episode: "It's very inspiring الحقيقة." (1.7 s) was tagged as an opinion moment and passed. The Pass 2 prompt now says a moment is usually several sentences and a single strong line is a hook candidate, not a moment. This is not a fixed-length rule (the rubric has none); it follows rubric B4, which needs a setup and a landing.

## Code

25. **LangGraph only connects the stages** (stage 2 → stage 3); all work is in normal functions that can run without it.
26. **Every pass takes an `ask` function** (default: `app.llm.call_model`), so tests use a fake model and never touch the network.

## Stage 5 (edit plan)

39. **The edit plan is code, plus one optional title call.** Pieces (cold open, then main part), captions and the video offset are numbers, so code makes them; only the title is meaning. Claude's call. The render step only follows the plan.
40. **Captions: at most 4 words, at most 2.5 s, a new caption at a 0.6 s pause, never across two sentences.** Claude's call (common short-video style). Change: `CAPTION_MAX_WORDS`, `CAPTION_MAX_SECONDS`, `CAPTION_BREAK_PAUSE_SECONDS`.
41. **A caption takes the reading direction of its whole sentence** (right-to-left when most letters are Arabic). Found on a real episode: "لما parents الـ least" would otherwise flip to left-to-right for one caption inside an Arabic sentence.
42. **Untimed words share the gap between their timed neighbours by length.** Real Stage 1 output has words with no time; captions must still show them.
43. **Video time = episode time + Stage 0 window start.** When Stage 0 keeps a test window (for example from 60 s), Stage 1's clock starts at 0 but the video does not. Read from `stage0/source.json`; 0 when it is missing.
44. **Default 9:16 framing `fit_blur`** (whole picture in the middle, blurred copy behind it), because a center crop cuts one person off in side-by-side podcast shots. Proposed to ammar 2026-12-19; face-following crop later. Change: `EDIT_LAYOUT`.

## Stage 6 (render)

45. **One FFmpeg call per clip** that cuts each piece, joins them, frames to 9:16 and burns in captions (ASS subtitles drawn by libass, which shapes Arabic and lays it out right to left). Checked on 2026-12-19 with real `ar_mixed` captions on a test video: letters joined, word order correct, times matched the plan.
46. **Each caption starts with an invisible direction mark** (right-to-left or left-to-right, from Stage 5), so a mixed line keeps its sentence's direction.
47. **A YouTube source downloads only the clip span + 2 s** with yt-dlp, cut at exact times, ORIGINAL audio track first (same rule as the data kit). Stage 0 code is unchanged. Not tested against YouTube yet (offline tests use a fake downloader). Change: `RENDER_DOWNLOAD_MARGIN_SECONDS`, `RENDER_VIDEO_FORMAT`.
48. **Font Arial** (ships with Windows, has Arabic). Free alternative: Noto Sans Arabic. Change: `RENDER_FONT`.
49. **A clip that fails to render is recorded in index.json; the others go on.**

## Connecting the scorer to new episodes

50. **`scorer_compare score` scores a new episode** with what the comparison saved (final trained head, final LoRA adapter, or the LLM with examples from all labelled episodes) and writes `stage3/scorer/<option>_scores.csv` inside the episode folder. Before this, the scorer only scored labelled episodes (cross-validation), so architecture 1 could not run on a new episode. The episode id is the one Stage 3 reads (stage1/episode.json, else the folder name). A saved head made with different window numbers is refused. Checked 2026-12-19: the saved `runs/scorer/model/scorer_trained.pkl` matches the windows of a real dataset episode (the encoder was not run).

## Stage 7 (review)

51. **The review page is a small local web page made with the Python standard library** (no Streamlit or other new package). It listens on 127.0.0.1 only and serves only `.mp4` files under stage6/ and stage7/.
52. **Adjust = move the main part's start and end by seconds, always measured from the original Stage 5 plan** (no drift when adjusting twice); captions are rebuilt from the Stage 1 words; the cold open and title stay. The new version goes to `stage7/<arch>/adjusted/`; Stages 5 and 6 files are never changed. A failed re-render saves nothing.
53. **Export copies only approved clips** to `stage7/<arch>/final/` in Stage 3's order, with `list.json` (titles, notes).

## One command

54. **`app/graph/pipeline.py` is the current pipeline** (LangGraph): check -> score (architecture 1, only when the scores file is missing) -> Stage 3 -> edit plan -> render. Any step error stops the run with a message, never a crash. The old `app/graph/graph.py` (old Stage 2 -> old Stage 3) is left as it was. Checked 2026-12-19 end to end on the real `ar_mixed` Stage 1 output with fake models and a test video, for both architectures: one clip accepted, planned and rendered each time.
