CLIX clip discovery: plan and checkpoint 

# CLIX clip discovery: plan and checkpoint 

_Podcast-first, Arabic and English · Status as of November 26, 2026_ 

Labels used below: **[Agreed]** was decided in discussion. **[Proposed]** is a suggestion that is not confirmed yet. **[Open]** still needs a decision. 

## 1. Checkpoint summary 

_To resume in a new chat, paste this section and say which stage you are working on._ 

**Goal:** find the best short clips in long podcast episodes (podcasts first, Arabic and English). 

#### **Pipeline:** 

1. **Stage 1, video analysis:** measures what is there (transcript, speakers, voice, sounds). 

2. **Stage 2, video understanding:** interprets what it means, in three passes, and produces an episode map plus tagged moments. 

3. **Stage 3, clip building:** picks and shapes clips with the agreed rubric and writes the titles. 

4. **Stage 4, clip check:** an independent fresh viewer judges the built clips and sends feedback to Stage 3 in a loop. It never edits. 

#### **Key decisions:** 

- Stage 3 is rubric-based, not a model trained on a podcast-and-clips dataset. The two approaches were not compared formally. 

- Rubric v2 has window rules (A), quality scores (B), and build rules (C). They are listed in section 6. 

- Core scores: Hook, Self-contained, Value given, Complete moment. Boosters: Delivery energy and Reactions (Reactions count double). 

- The title is written in Stage 3 and only checked in Stage 4. 

- Episodes are too long for one big JSON. Stage 2 works in layers: a skeleton pass, a parallel detail pass, and a link pass. The episode map (segments, entities, links) is stored as a small index plus pointer files. 

- Stage 2 describes, Stage 3 decides, Stage 4 judges independently. 

Page 1 of 11 

CLIX clip discovery: plan and checkpoint 

**Open:** how long a silence must be before it is trimmed, the pass mark for core scores, the exact Reactions weight, whether the cold open goes on every clip or only weak openings, Stage 4 details and tests, and how the Stage 1 tools perform on mixed Arabic and English speech. 

**Next step:** write exact inputs and outputs for each Stage 2 pass. 

## 2. Terms 

- **Analysis vs understanding:** analysis measures (words, speakers, loudness). Understanding interprets (topics, questions and answers, key moments). 

- **Moment:** the smallest complete unit worth considering as a clip. Stage 3 builds a clip from it. 

- **Clip:** what Stage 3 builds from a moment. It may start earlier for context, get a cold open, and have silence trimmed. 

- **Episode map:** the segments, entities, and links of one episode. 

- **Entity:** a person or thing introduced earlier and mentioned again later, like “my brother” or “that startup.” 

- **Skeleton:** the small whole-episode overview made of segments, short summaries, and entities. 

- **Cold open:** start with the strongest line, then play the moment from its real beginning, so the hook lands again as the payoff. 

- **Core vs booster:** core criteria must score decently or the clip fails. Boosters add points when present, and their absence is not a fail. 

- **Fresh viewer:** the Stage 4 evaluator, which sees only the finished clip and its title. 

## 3. Principles 

- **[Agreed]** One shared clock in seconds. Every item has a start, an end, and a confidence score. 

- **[Agreed]** Stage 2 describes (tags and hints). Stage 3 decides and scores. Stage 4 judges independently. 

- **[Agreed]** Exact rules are checked in plain code. Judgment calls are made by AI with evidence (a timestamp or a quote). 

- **[Agreed]** Layered storage: a small index is always available and detail is fetched only when needed. No single giant JSON. 

Page 2 of 11 

CLIX clip discovery: plan and checkpoint 

- **[Agreed]** Good clips can be good in different ways. A rule rejects a clip only when the clip is truly broken. Fixable things, like long silence, are edited, not rejected. 

## 4. Stage 1: video analysis 

**Purpose:** measure what is in the episode, with no interpretation. 

#### **Outputs [Agreed]** 

1. Transcript: every sentence with start and end time, text, language (Arabic or English), word-level times, and confidence. 

2. Speaker turns: who speaks when, including overlaps. 

3. Voice curve: about every second per speaker, loudness, speaking speed, and pitch variation. Compare each speaker to their own average, because voices differ **[Proposed]** . 

4. Sound events: laughter, silence, and music-only stretches, each with start, end, and confidence. 

5. Optional later: faces and shots (video), for vertical cropping and facial reactions. 

**Tool candidates [Proposed].** These come from the papers reviewed. Check Arabic and mixed-language performance and licenses (free and open-source only) before committing. 

- Word-level transcription: WhisperX (used in the Rhapsody study). Speaker labeling (diarization). 

- Voice features plus an emotion model that scores arousal (used in Rhapsody). A laughter detector (a ResNet-based one was used in a podcast dataset study). Silence by a simple threshold in code. 

#### **Notes and risks** 

- Splitting audio into chunks for speed is fine, but speaker labels must stay consistent across chunks. Label speakers on the whole episode, or match voices across chunks. Overlapping speech lowers transcript and speaker accuracy, which hurts “who laughed.” 

- Mixed Arabic and English speech can break transcription and sentence boundaries. Most research tools here were built and tested on English. 

**Done when [Proposed]:** on one test episode, all four outputs exist on one clock, and a 5- minute spot check by ear confirms timing, language tags, and who laughed. 

Page 3 of 11 

CLIX clip discovery: plan and checkpoint 

## 5. Stage 2: video understanding 

**Purpose:** turn Stage 1 signals into an episode map and tagged moments that Stage 3 can use. 

**Why several passes [Agreed]:** one pass over a whole episode loses detail. Research on long videos reports that naive chunking fragments information and loses global coherence, and that layered (hierarchical) memory fixes this. 

#### **Pass 1, skeleton** 

- Input: the full transcript and speaker turns. 

- Output: segments (id, start, end, short title, 1-2 line summary), an entity list (name, first mention, one-line introduction), and a short episode summary. 

- Size goal: small enough to fit in one prompt (for a 2-hour episode, roughly 30 segments). 

#### **Pass 2, detail (parallel, one worker per segment)** 

- Input: that segment's transcript, a few overlapping sentences from its neighbors, the skeleton, and the Stage 1 signals for that time range. 

- Output: questions and answers inside the segment; moments with type, parts, hook candidates, value, needs-context flags, reactions, and an energy summary; ad or sponsor flags; and unresolved references (things the segment refers to that the worker cannot see). 

#### **Pass 3, link** 

- Input: the unresolved references, the entity list, and the skeletons. 

- Output: typed links with confidence: refers to, answers, continues, sets up. Also question-answer pairs that span segments. 

- References can be resolved lazily, only for the moments Stage 3 is actually considering **[Proposed]** . 

#### **Episode map [Agreed]** 

Segments: topic parts with start, end, title, and summary. 

- Entities: people or things with first mention and a one-line introduction. 

- Links: refers to (a reference points back to an earlier part), answers (a question and its answer), continues (a topic returns later), sets up (setup in one part, payoff in another). 

#### **Moment record (fields) [Agreed]** 

Page 4 of 11 

CLIX clip discovery: plan and checkpoint 

- moment id, start, end, confidence 

- type: story, joke, advice, opinion, debate, or fact 

- parts: setup, point, landing (each with start and end) 

- hook candidates: time, why it grabs, makes sense alone (yes or no), gives away the answer (yes or no) 

- value: one line on what the viewer gains 

- needs-context flags: the phrase, its time, and how far back to extend the clip to fix it reactions: type, who, time, the lines that triggered it, and strength (relative to that speaker's usual behavior **[Proposed]** ) 

- energy: average and peak compared with the rest of the episode 

- ad flag 

Hook strength and similar fields are hints, not final scores. Stage 3 makes the decisions. 

#### **Which Stage 3 criterion needs what** 

- Hook: hook candidates. 

- Self-contained: needs-context flags and links. 

- Value given: tagged value moments. 

- Complete moment: type and parts. 

- Delivery energy: energy summary. 

- Reactions: reaction events linked to their trigger, with speaker labels. 

- Title check: segment summaries. 

- Rules A and C: question-answer pairs, ad segments, and sentence boundaries (from Stage 1). 

**Storage [Proposed]:** a small index plus pointer files (for example skeleton, entities, links, and one file per segment). Stage 1 raw data stays in separate files. Stage 3 fetches full text only for the moments it is considering. 

**Done when [Proposed]:** the skeleton for a full episode fits in one prompt, the detail pass runs on all segments in parallel, and a hand-picked set of known references resolves correctly. 

## 6. Stage 3: clip building 

**Purpose:** from Stage 2's moments, build clips and score them with the rubric. 

Page 5 of 11 

CLIX clip discovery: plan and checkpoint 

### A. Window rules [Agreed] 

Must pass (checked by code): 

1. Start and end on full sentence boundaries. 

2. If a question is inside the clip, its answer ends inside too. 

3. No ad or sponsor reads. 

Edit rule (fix it, do not reject the clip): trim long silence and music-only stretches. Keep short pauses, because they carry timing for jokes. 

Removed: the overlapping-speech rule(where 2 speakers speak at the same time) and the fixed-length rule. Length follows the story, and platform limits are an output setting later. 

### B. Quality criteria [Agreed] 

Scored 1-5, each with evidence (a timestamp or a quote). 

#### **Core (the clip fails if these score low):** 

1. **Hook:** the first sentence grabs attention. 

2. **Self-contained:** it makes sense with no earlier context and covers one topic. Red flags are “as I said earlier” and unexplained “he” or “that.” 

3. **Value given:** the viewer gets an insight, advice, a surprising fact, or a strong opinion. 

4. **Complete moment:** a setup and a landing that fit the clip type. Story: the ending. Joke: the punchline. Advice: the takeaway. Opinion: the claim plus its reason. Debate: a clear point and a response. Not every good clip is a story. 

#### **Boosters (absence is not a fail):** 

5. **Delivery energy:** how lively the voice is. A flat voice with great content is not penalized. Laughter belongs to Reactions. 

6. **Reactions (counted double):** laughter, “wow,” gasps, challenges, or a quiet serious response in sad stories. 

**Title check:** the title matches what the clip delivers. Stage 3 writes it and Stage 4 checks it. 

### C. Build rules [Agreed] 

1. **Track questions and answers:** mark every question and where its answer ends. A candidate runs from the question to the end of the answer. If a clip starts mid-answer, check that it still makes sense without the question. 

Page 6 of 11 

CLIX clip discovery: plan and checkpoint 

2. **Hook first, then the moment (cold open):** put the hook line first, then play the moment from its real beginning, so the hook lands again as the payoff. The hook must be a complete sentence that makes sense alone and does not give away the whole answer. 

3. **Write the title in Stage 3** to match the final clip. Stage 4 checks it and sends feedback if it does not match, and Stage 3 rewrites it. 

### Process [Proposed] 

1. Take candidate moments from Stage 2. 

2. Shape the window: extend the start to cover needed context (follow refers-to links), end at the answer's end, and trim long silence. 

3. Apply the cold open if the natural opening is weak. 

4. Write the title. 

5. Score every criterion with evidence. 

6. Send the clip record to Stage 4 and revise when feedback arrives. 

#### **Clip record (fields) [Proposed]** 

- clip id 

- pieces in play order, each with start and end (with a cold open, the first piece is the hook line) 

- title 

- edits applied (for example, silence trimmed) 

- one score per criterion, each with its evidence 

- notes for Stage 4 

**Open:** the silence threshold, the pass mark for core scores, the Reactions weight (double is a starting guess), and whether the cold open goes on every clip or only weak openings. 

## 7. Stage 4: clip check 

**Need [Agreed]:** a fresh, reliable evaluator that looks at a built clip and judges it as a human would, separates good from bad, and sends feedback to Stage 3 in a loop until a good clip is produced. 

**The problem:** if Stage 4 uses the same criteria and the same information as Stage 3, it will tend to approve everything. Research reports that LLM judges can favor their own outputs, although some recent work argues this is partly a measurement artifact. 

Page 7 of 11 

CLIX clip discovery: plan and checkpoint 

#### **Proposed design [Proposed, not confirmed]** 

1. **Independent inputs:** the evaluator sees only the finished clip and its title. No tags, no episode map, no builder reasoning, no rubric names. 

2. **A different model** from the one that builds the clips. 

3. **Viewer questions, not rubric questions** (list below), answered with timestamps. 

4. **Observer and scorer are separate:** the evaluator writes observations, and a separate step (code or another AI call) turns them into pass or fail per criterion and writes feedback for Stage 3. 

5. **Plain-code checks run first:** sentence-boundary alignment, overlap with ad segments, remaining long silence, and question-answer completeness. 

6. **Hunt for problems** instead of confirming quality: list each problem with a timestamp, or say none found. 

7. **Compare candidates** against each other and keep the best few. 

8. **Pass audio signals as text too** (energy curve, laughter events). In the Rhapsody tests, raw audio given to a general model did not consistently beat text alone. 

9. **Reason first, then give the verdict.** 

#### **Viewer questions** 

After 3 seconds, would you keep watching, and why? 

- In one sentence, what is this about and what did you learn? 

- What did you not understand? 

- When did your attention drop? 

- Did anything make you react (laugh, surprise)? 

- Did the ending feel finished? 

- Would you share it (1-5)? 

These map onto Hook, Self-contained, Value, Reactions, and Complete moment. Compare the evaluator's one-sentence summary with the title to check Title match. 

#### **Problems to hunt** 

- The jump from hook to story feels jarring. 

- A dull stretch where viewers would leave. 

- The opening, heard cold, does not work as a hook. 

- The title no longer matches the final cut. 

- The hook gives away the whole answer. 

Page 8 of 11 

CLIX clip discovery: plan and checkpoint 

Someone who never heard the episode would be confused. A line is repeated awkwardly. 

#### **Feedback and loop rules** 

- Feedback must be specific, for example: ends mid-thought at 12:02, extend to 12:09. Allow 2-3 rounds at most, then drop the candidate and move on. A long episode has other candidates. 

- Retry only fixable problems (cut points, title). Boring cannot be fixed by trimming. 

#### **Reliability tests (no dataset needed)** 

- Planted defects: damage good clips on purpose (cut the start mid-sentence, remove the hook, swap in the wrong title). The evaluator must catch them. 

- Good vs weak ranking: pick about 10 clips yourself. The evaluator must rank the good ones above the weak ones. 

- Repeat test: run the same clip 3 times. The verdict should not change. 

- If possible, have 10-15 clips rated by a few people and compare with the evaluator. 

**Output:** ranked clips with evidence. 

## 8. Evidence behind the rubric 

- **Spotify's podcast previews (deployed at scale):** previews should open engagingly, build logically, exclude ads, start and end on complete thoughts, fit the episode's theme, and run about a minute. Human review used three yes-or-no questions: understandable, enough context, interesting. 

- **Rhapsody (COLM 2025):** highlights taken from YouTube's most-replayed data, which is subjective and biased toward the first segment. A small fine-tuned model beat zero-shot GPT-4o and Gemini, but absolute performance was low (best hit rate about 49%). English only, and the labels show what viewers replay, not clip boundaries. 

- **Reactions:** an older podcast study treated laughter and short listener responses (like “wow”) as signs of hot spots. This evidence is thinner than Spotify's. Reactions are weighted double by our decision. 

- **Energy:** a Douyin study found engagement peaks at moderate vocal emotional arousal. We decided a flat voice with strong content should not be penalized. 

- **Story:** storytelling was one of four factors in a study of 10,240 Weibo videos (with content matching, information relevance, and emotionality). In 20 creator-made short videos, highlights outnumbered summaries (13 to 7). This is why “story” became 

Page 9 of 11 

CLIX clip discovery: plan and checkpoint 

#### “complete moment.” 

- **Hooks and captions:** industry guides (Adobe, CapCut) say viewers decide in the first 2-3 seconds and many watch muted. This is advice, not proven thresholds. Blog posts quoting exact percentages show no method. 

- **Long videos:** HAVEN, GCAgent, AOP-Agent, and VideoARM support layered memory and building a global overview from the transcript before the detail pass. They answer questions about videos. None test clip finding. 

- **Stage 4:** studies of LLM judges report self-preference bias. Splitting the evaluation into dimensions cut it by about 31.5% on average, and reasoning before the verdict also helped. The evidence is mixed. 

- **Datasets:** Rhapsody and Repurpose-10K exist, but their labels do not capture this rubric. Repurpose-10K clips began as AI-tool suggestions that creators then refined. The current direction does not train on them. 

## 9. Risks and open decisions 

- Mixed Arabic and English speech may break Stage 1 transcription, sentence boundaries, and language tags. 

- Overlapping speech lowers speaker accuracy, which hurts reaction detection. Most research tools and studies cited were built or tested on English. 

- **[Open]** Silence length before trimming. 

- **[Open]** Pass mark for core criteria. 

- **[Open]** Exact Reactions weight. 

- **[Open]** Cold open on every clip or only weak openings. 

- **[Open]** Stage 4 design details and the reliability tests. 

- The rubric approach was not compared formally with a model trained on a podcastand-clips dataset. Revisit if rubric results are weak. 

## 10. Next steps 

1. Write exact inputs, outputs, and prompts for each Stage 2 pass. 

2. Choose Stage 1 tools and test them on a short Arabic and English sample. 

3. Set the open numbers (silence length, core pass mark, Reactions weight). 

4. Write the Stage 4 viewer prompt and run the planted-defect tests. 

5. **[Proposed]** Pick a small test set of 3-5 episodes to run through the whole pipeline. 

Page 10 of 11 

CLIX clip discovery: plan and checkpoint 

## 11. Sources 

With links: 

- Spotify podcast preview generation (arXiv 2505.23908): https://arxiv.org/html/2505.23908v1 

- Rhapsody podcast highlights (arXiv 2505.19429): https://arxiv.org/html/2505.19429v2 

- HAVEN, hierarchical long video understanding (arXiv 2601.13719): https://arxiv.org/html/2601.13719v2 

- GCAgent, global-context-aware video agent (arXiv 2511.12027): https://web3.arxiv.org/pdf/2511.12027 

- AOP-Agent, active omni-modal perception (arXiv 2605.28192): https://arxiv.org/pdf/2605.28192 

- VideoARM, agentic reasoning over hierarchical memory (arXiv 2512.12360): https://arxiv.org/pdf/2512.12360v2 

No link saved during our discussion (search by name): Repurpose-10K (AAAI 2025), Lotus (short videos from long videos), the older podcast hot-spot study (Sumi et al., 2009), the Haha-Pod laughter detection work (Gillick et al.), the Weibo short-video study (Liao and Yang, 2023), the Douyin vocal-arousal study, and the LLM-judge self-preference studies. Adobe and CapCut hook guides are industry advice, not research. 

Page 11 of 11 

