# CLIX Stage 2: Video understanding

Nov 26, 2026 · @ammar

Stage 2 turns Stage 1's measurements into an episode map: segments, threads, entities, links and tagged moments. It works in three passes. It describes; Stage 3 decides.

## At a glance

&#91;embedded content: Stage 2 flow · 3 passes, 2 code steps\]

Pass 1 builds the overview, Pass 2 workers add detail side by side, then code and Pass 3 reconnect everything into the episode map. Steps marked (code) use no model.

## Outline

Use this list to explain Stage 2. Items marked **New** came from our design discussion and are not yet in the project checkpoint.

1. **Purpose**
   - Turns Stage 1 measurements into meaning
   - Analysis says *what* was said; understanding says *what it means*
   - Describes and tags only. Stage 3 decides what makes a good clip
2. **Input (from Stage 1)**
   - Transcript with sentence IDs, speaker turns, voice curve and sound events
3. **Why three passes**
   - An episode is too long to understand well in one pass
   - Cutting it into pieces loses the links between parts
   - Solution: overview first, then details in parallel, then reconnect
4. **Pass 1, Skeleton**
   - Reads the whole episode, or windows of it when it is too long (**New**)
   - Splits it into topic segments (about 30 for 2 hours), each with a title and summary
   - Labels each segment's thread and kind (**New**)
   - Lists entities: people and things mentioned again later
5. **Pass 2, Detail (one worker per segment, in parallel)**
   - Finds questions and answers, and moments with setup, point and landing
   - Suggests hook candidates and flags missing context
   - Links reactions to the lines that caused them, and flags ads
   - Marks incomplete moments and moments cut by a segment edge (**New**)
   - Code adds energy numbers and repairs split moments (**New**)
6. **Pass 3, Link**
   - Resolves references across segments
   - Four link types: refers to, answers, continues, sets up
7. **Output: the episode map**
   - Segments, threads, entities, links and tagged moments
   - Stored as a small index plus one file per segment, not one giant JSON
8. **Rules it follows**
   - Segments organize the work; they are not clip boundaries
   - The model answers with sentence IDs; code converts them to times
   - Code checks the format, that IDs exist and that there are no gaps
   - Code handles numbers; the model handles meaning
9. **Tools**
   - Python, Pydantic, a local model through Ollama (vLLM later), JSON files, LangGraph
10. **How we know it works**
    - A hand-labeled answer key for one difficult episode
    - Compare the model's segments, moments and links with it

## Input and preparation

Stage 2 reads the five Stage 1 files, checks them, and turns them into short text lines the model can read.

| Stage 1 file | Used by | For |
| --- | --- | --- |
| `transcript.json` | Pass 1 (short form), Pass 2 (full) | Sentence IDs, speakers, text |
| `speakers.json` | Pass 2 | Who asked, answered and reacted |
| `events.json` | Pass 2 (inline markers), code | Reactions, silence, music |
| `voice.json` | Code only | Energy numbers |
| `episode.json` | Code only | Episode length, chunk edges |

**Preparation steps (code):**

1. Load the files and run the code checks from the Stage 1 requirements document.
2. Build the short lines for Pass 1. Pass 1 needs only ID, speaker and text:

```text
S0411|SPK1|So what happened to that company with the motorbike?
```

3. Build the fuller lines for Pass 2, with events written in:

```text
S0416|SPK2|Exactly, and Karim was celebrating every new order!  [E0103 laughter: SPK1]
```

4. Count the tokens of the full Pass 1 text. A token is a piece of a word; models measure input in tokens. The count decides whether Pass 1 runs in one call or in window mode.

**Why short lines:** the full JSON repeats field names and holds a record for every word. Pass 1 does not need any of that, so short lines may let a whole episode fit.

## Pass 1: Skeleton

Pass 1 builds a small overview of the whole episode before anyone looks at details.

**Input:** every sentence in short form (ID, speaker, text).

**Output fields**

| Item | Field | Meaning | Status |
| --- | --- | --- | --- |
| Segment | `start_id`, `end_id` | First and last sentence | Agreed |
| Segment | `title`, `summary` | Short title, 1–2 line summary | Agreed |
| Segment | `thread` | Topic name; segments on the same topic share it | New |
| Segment | `kind` | `main`, `tangent`, `ad`, `intro`, `outro` or `other` | New |
| Segment | `unfinished` | Window mode only: may continue past the window | New |
| Entity | `name`, `first_mention_id`, `intro` | Person or thing, where it first appears, one-line intro | Agreed |
| Episode | `episode_summary` | A short summary | Agreed |

**Code then:**

- Adds segment IDs (`SEG01`, `SEG02`, …) and start and end times
- Checks that every ID exists
- Checks that segments are in order and cover every sentence with no gaps or overlaps

The segment list is small (about 30 segments for 2 hours), so it fits in one prompt for the later passes.

### Window mode (New)

Use window mode when the episode text does not fit the model's context limit. The model reads the episode in windows, carrying a short memory from one window to the next.

```text
Window 1 (start)       → SEG01, SEG02 done, SEG03 unfinished
        ↓ memory: segments so far, entities, thread names
Window 2 (starts at the first sentence of SEG03)
                       → SEG03, SEG04 done, SEG05 unfinished
        ↓ memory grows
... until the end
        ↓
Merge step: one call reads only the segment list
```

1. **Restart at the unfinished segment.** The next window begins at its first sentence, so no topic is split by the cut.
2. **Carry memory.** Later windows know the entities and thread names found earlier. The prompt asks the model to reuse existing thread names.
3. **Size each window** as: context limit − instructions − memory − room for the answer. With a 32K-token context, start around 15–20K tokens per window.
4. **Long-topic rule.** If the unfinished segment is longer than about half a window, close it at the window edge. Otherwise the loop cannot move forward.
5. **Merge step.** One call reads the segment list and merges neighbors that are really one topic, duplicate entities ("my brother" = "Ahmed") and duplicate thread names ("Tawseel" = "the delivery app").

**Trade-off:** windows run one after another, so window mode is slower. Pass 1 needs only a few calls, so this is acceptable.

## Pass 2: Detail

Pass 2 runs one worker per segment, in parallel, and describes everything clip-worthy inside it.

**Input for each worker:**

- The segment's lines, with events written in
- A few sentences before and after it, marked as context only
- The skeleton (segments, threads, entities)
- The Stage 1 signals for that time range

**Output fields**

| Item | Field | Meaning | Status |
| --- | --- | --- | --- |
| Segment | `ad` | Is this an ad or sponsor read? | Agreed |
| Question | `question_id`, `answer_start_id`, `answer_end_id` | A question and where its answer runs; answer may be `null` if it is not in this segment | Agreed |
| Moment | `type` | `story`, `joke`, `advice`, `opinion`, `debate` or `fact` | Agreed |
| Moment | `start_id`, `end_id`, `confidence` | Where the moment runs | Agreed |
| Moment | `parts` | `setup`, `point`, `landing`; each may be `null` | Agreed (null is New) |
| Moment | `complete` | `false` if the moment has no proper ending | New |
| Moment | `cut_at_start`, `cut_at_end` | The moment seems to continue past the segment edge | New |
| Moment | `hook_candidates` | Sentence, why it grabs, makes sense alone, gives away the answer | Agreed |
| Moment | `value` | One line on what the viewer gains | Agreed |
| Moment | `needs_context` | Phrase, sentence, and where it points (`null` if unknown) | Agreed |
| Moment | `reactions` | Type, who, sentence or event, trigger lines | Agreed |
| Segment | `unresolved_references` | Things the worker cannot see, for Pass 3 | Agreed |

**The empty answer is allowed (New).** Any field whose true answer might be "none" accepts `null` or an empty list. If a field must be filled, the model will invent something.

**Code then:**

- Adds moment IDs (`SEG11-M01`) and times
- Adds energy: average and peak compared with the speaker's own usual voice, as percentiles. "94th percentile" means louder than 94% of that speaker's moments in the episode.
- Adds reaction strength, compared with each speaker's usual behavior
- Checks that IDs exist, parts are in order (setup, point, landing) and answers come after their questions

### Edge repair (New)

A segment boundary may fall in the middle of a story. Workers mark this instead of guessing the part they cannot see.

1. A worker marks a moment that touches its segment's edge with `cut_at_start` or `cut_at_end`.
2. Code pairs them: `cut_at_end` in SEG04 with `cut_at_start` in SEG05.
3. Code runs one extra Pass 2 call on just those sentences joined together.
4. The new single moment replaces the two halves.

If only one side marked it, run the repair on the flagged moment plus the neighboring segment.

## Pass 3: Link

Pass 3 reconnects the episode: it resolves what Pass 2 workers could not see and records how segments relate.

**Input:**

- Unresolved references from Pass 2
- Questions whose answers were not inside their segment
- The entity list
- The segment list with summaries and threads
- A segment's full text, fetched only when the model is unsure

**Link types**

| Type | Meaning | Direction |
| --- | --- | --- |
| `refers_to` | A later phrase points back to something introduced earlier | Points back in time |
| `answers` | A question in one segment is answered in another | Points forward |
| `continues` | A topic returns later | Points forward |
| `sets_up` | A setup in one part pays off in another | Points forward |

Links point to **sentences** where possible, not only segments. Stage 3 needs to know exactly where needed context starts.

```json
{"type": "refers_to", "source_id": "S0411", "target_id": "S0041", "confidence": 0.9}
```

**Threads help (New).** Code lists segments that share a thread as `continues` candidates. Pass 3 confirms them and decides the link type.

**Code then:**

- Fills `points_to` in the matching `needs_context` flags
- Checks that every ID exists
- Checks direction: a `refers_to` target is earlier than its source; the other types point forward

**Lazy option (Proposed):** resolve references only for moments Stage 3 is actually considering.

## Output and storage

Stage 2 saves the episode map as a small index plus pointer files, so Stage 3 loads only what it needs.

```text
episode_001/
├── stage1/               raw Stage 1 files, unchanged
└── stage2/
    ├── index.json        small: segment IDs, times, titles, threads, kinds, moment IDs, ad flags, file paths
    ├── skeleton.json     segments, summaries, episode summary
    ├── entities.json     people and things
    ├── links.json        all links
    └── segments/
        ├── SEG01.json    questions, moments, references for that segment
        └── ...
```

An `index.json` entry:

```json
{"id": "SEG11", "start": 2403.5, "end": 2442.8, "title": "Why Tawseel failed",
 "thread": "Tawseel", "kind": "main", "ad": false,
 "moments": ["SEG11-M01"], "file": "segments/SEG11.json"}
```

Stage 3 reads the index, picks candidate moments, then opens only those segment files and follows their links.

## Handling tricky podcast structure

Segments are shelves for organizing the work, not the truth about topics and not where clips are cut. Moments use sentence IDs, so a wrong segment boundary does not have to break anything.

| Case | Example | How Stage 2 handles it | Where |
| --- | --- | --- | --- |
| One topic in several segments | Tawseel introduced early, its failure told 35 minutes later | Same `thread` on each segment; Pass 3 confirms `continues` | Pass 1, Pass 3 |
| A moment split by a segment edge | A story starts at the end of SEG04 and ends in SEG05 | `cut_at_start` / `cut_at_end`, then an edge repair call | Pass 2, code |
| Incomplete story | The host cuts to an ad and the story never returns | `complete: false`, `landing: null`; Stage 3 fails Complete moment | Pass 2 |
| Side story inside a topic | A wedding story during the startup talk | `kind: "tangent"`, same thread | Pass 1 |
| Callback joke | The "one motorbike" joke an hour later | `refers_to` link and a needs-context flag | Pass 2, Pass 3 |
| Same story told twice | The guest repeats it later | `continues` link; Stage 3 picks the better telling | Pass 3 |
| Setup and payoff far apart | "We'll get to it", then the story 35 minutes later | `sets_up` link; Stage 3 may use a stitched clip | Pass 3 |
| Talking over each other | Both speakers at once | Lower confidence; Stage 1 already marks overlaps | Pass 2 |
| Sarcasm | "Great plan, losing money on every order" | Can be misread; caught by the answer key and Stage 4 | Testing |
| Non-topic parts | Intro, ads, reading comments, games | `kind`: `intro`, `ad`, `outro` or `other` | Pass 1 |

**Same thread, different names.** The model may call one topic "Tawseel" and later "the delivery app". In window mode, memory carries existing thread names and the prompt asks the model to reuse them. The Pass 1 merge step joins duplicates.

## Worked example

This follows one story from a made-up 2-hour episode through all three passes. Names, times and values are invented, but the IDs, times and links match each other. The text is in English for readability; real lines mix Egyptian Arabic and English.

### Stage 1 input (excerpt)

```text
ID     time (s)        speaker  text
...
S0040  301.2–305.0     SPK1     So before this company, what were you doing?
S0041  305.6–311.4     SPK2     In 2019 I started a delivery app called Tawseel with my friend Karim.
S0042  311.8–315.0     SPK2     It was just the two of us and one motorbike.
S0043  315.6–317.8     SPK1     One motorbike for all of Cairo?
S0044  318.2–320.6     SPK2     For Nasr City only, to be fair.
S0045  323.0–326.4     SPK2     Anyway, how it ended is a long story. We'll get to it.
...                             (about 35 minutes later)
S0408  2384.0–2391.5   SPK1     This part of the episode is sponsored by PayNow.
S0409  2391.8–2402.0   SPK1     PayNow lets you pay all your bills from one app.
S0410  2403.5–2406.0   SPK1     Okay, back to our story.
S0411  2406.3–2410.1   SPK1     So what happened to that company with the motorbike?
S0412  2410.8–2413.0   SPK2     Honestly? We ran out of money in four months.
S0413  2416.4–2420.9   SPK2     Every delivery cost us more than the customer paid.
S0414  2421.2–2424.0   SPK2     So every new order made us lose more money.
S0415  2424.5–2427.0   SPK1     Wait, so the more you grew, the more you lost?
S0416  2427.3–2431.2   SPK2     Exactly, and Karim was celebrating every new order!
S0417  2434.5–2440.2   SPK2     The lesson: before you grow, make sure one order makes money.
S0418  2440.6–2442.8   SPK1     That's a hard lesson.
S0419  2443.5–2446.0   SPK1     Let's talk about your second company.

Events
E0011  laughter  SPK1  319.9–321.8
E0102  silence   —     2413.0–2416.4
E0103  laughter  SPK1  2430.6–2434.0
E0104  laughter  SPK2  2431.3–2433.5
```

### Pass 1 output (3 of about 30 segments)

```json
{
  "segments": [
    {"start_id": "S0038", "end_id": "S0047", "title": "The guest's first startup",
     "summary": "In 2019 the guest started Tawseel, a delivery app, with his friend Karim and one motorbike. He says the ending is a story for later.",
     "thread": "Tawseel", "kind": "main"},
    {"start_id": "S0408", "end_id": "S0409", "title": "Sponsor read",
     "summary": "The host reads an ad for PayNow.",
     "thread": null, "kind": "ad"},
    {"start_id": "S0410", "end_id": "S0418", "title": "Why Tawseel failed",
     "summary": "Tawseel ran out of money in four months because each delivery lost money. Lesson: make one order profitable before growing.",
     "thread": "Tawseel", "kind": "main"}
  ],
  "entities": [
    {"name": "Tawseel", "first_mention_id": "S0041", "intro": "Delivery app the guest started in 2019"},
    {"name": "Karim", "first_mention_id": "S0041", "intro": "The guest's friend and Tawseel co-founder"}
  ]
}
```

Code names them SEG02, SEG10 and SEG11, and adds times: SEG11 runs from 2403.5 to 2442.8. SEG10 ends at S0409 and SEG11 starts at S0410, so there is no gap.

### Pass 2 output (the SEG11 worker)

The worker reads SEG11's lines with events written in, S0408–S0409 and S0419 as context, and the skeleton.

```json
{
  "ad": false,
  "questions": [
    {"question_id": "S0411", "answer_start_id": "S0412", "answer_end_id": "S0417"},
    {"question_id": "S0415", "answer_start_id": "S0416", "answer_end_id": "S0416"}
  ],
  "moments": [{
    "type": "story",
    "start_id": "S0411", "end_id": "S0417",
    "parts": {
      "setup":   {"start_id": "S0411", "end_id": "S0412"},
      "point":   {"start_id": "S0413", "end_id": "S0416"},
      "landing": {"start_id": "S0417", "end_id": "S0417"}
    },
    "complete": true,
    "cut_at_start": false, "cut_at_end": false,
    "hook_candidates": [
      {"sentence_id": "S0415", "why": "Surprising: growing made it worse",
       "makes_sense_alone": true, "gives_away_answer": false},
      {"sentence_id": "S0412", "why": "Fast, dramatic failure",
       "makes_sense_alone": true, "gives_away_answer": true}
    ],
    "value": "Growing a business that loses money on every order only makes the losses bigger.",
    "needs_context": [
      {"phrase": "that company with the motorbike", "sentence_id": "S0411", "points_to": null},
      {"phrase": "Karim", "sentence_id": "S0416", "points_to": "S0041"}
    ],
    "reactions": [
      {"type": "challenge", "who": "SPK1", "sentence_id": "S0415", "trigger_ids": ["S0414"]},
      {"type": "laughter", "who": "SPK1", "event_id": "E0103", "trigger_ids": ["S0416"]},
      {"type": "laughter", "who": "SPK2", "event_id": "E0104", "trigger_ids": ["S0416"]}
    ],
    "confidence": 0.85
  }],
  "unresolved_references": [
    {"ref_id": "R1", "phrase": "that company with the motorbike", "sentence_id": "S0411"}
  ]
}
```

- **Karim is already resolved,** because the entity list says where he was introduced.
- **"That company with the motorbike" stays unresolved.** The worker sees only SEG11, so it leaves it for Pass 3.
- **Code adds:** ID `SEG11-M01`, times 2406.3 to 2440.2, energy (average at SPK2's 62nd percentile, peak at the 94th at 2429.0) and reaction strength.

### Pass 3 output

```json
{"links": [
  {"type": "refers_to", "source_id": "S0411", "target_id": "S0041", "ref_id": "R1", "confidence": 0.9},
  {"type": "sets_up", "source_id": "S0045", "target_id": "S0411", "confidence": 0.8},
  {"type": "continues", "source_segment": "SEG02", "target_segment": "SEG11", "confidence": 0.85}
]}
```

The `continues` link was proposed by code because SEG02 and SEG11 share the thread "Tawseel". Code then fills `points_to: "S0041"` for R1.

### How Stage 3 will use it

| Stage 3 question | What Stage 2 gives it |
| --- | --- |
| Where do the cuts go? | S0411 to S0417, both full sentences |
| Best hook? | S0415 makes sense alone and does not give away the answer |
| Self-contained? | Both context needs point 35 minutes back, too far to include. Stage 3 decides whether the title can fix it or the clip scores lower |
| Complete moment? | A story with setup, point and landing |
| Reactions? | One challenge and two laughs |
| Edits? | Silence E0102 (3.4 s) may be trimmed, depending on the open threshold |
| Ads? | SEG10 ends before the clip starts, so it is not included |

Stage 2 decided nothing about quality. It only described the story so Stage 3 can judge it.

## Tools and build order

Stage 2 needs plain Python with a few libraries, a local model and JSON files. All are free.

| Job | Tool | What it does |
| --- | --- | --- |
| Define each pass's input and output | Pydantic | Lists the exact fields and rejects data that does not match |
| Run the model locally | Ollama to start, vLLM for full runs | Loads the model and answers requests from Python |
| Run Pass 2 workers in parallel | `asyncio` | Sends several segments without waiting for each one |
| Energy and reaction strength | pandas / NumPy | Math on Stage 1 signals |
| Storage | JSON files | Index plus pointer files |
| Connect the stages | LangGraph | Runs the passes in order now; runs the Stage 3 and 4 loop later |

**Notes:**

- Ollama handles one request per model at a time by default on most systems. Raise `OLLAMA_NUM_PARALLEL` for parallel workers; it needs more GPU memory.
- Ollama's default context is small. Set it to fit your Pass 1 text or window size.
- LangGraph connects the passes; the work itself stays in normal Python functions.

### Build order

1. Load and check the Stage 1 files.
2. Build the short and full text lines, and count tokens on one real episode.
3. Write the Pydantic formats for Pass 1, then Passes 2 and 3.
4. Make an answer key from one difficult episode: topic changes, entities, about 10 references and about 10 moments. Include a returning topic, an interrupted story and a side story.
5. Build Pass 1 (one-call or window mode), test 2–3 models and compare with the answer key.
6. Build Pass 2 and edge repair, and compare moments with the answer key.
7. Build Pass 3 and compare links with the answer key.
8. Connect the passes in `pipeline.py` with LangGraph and save the output files.

### Done when

- The skeleton for a full episode fits in one prompt (Proposed)
- Pass 2 runs on all segments in parallel (Proposed)
- A hand-picked set of known references resolves correctly (Proposed)
- A moment split by a segment edge is repaired into one moment (New)

## Open decisions

- [x] Which GPU and how much memory? RTX 4070 laptop, 8 GB: small models only, so the Google Gemini API free tier is the default and local Ollama the backup (decided 2026-11-28).
- [ ] Which model: Gemma 4, Jais 3 or Qwen3.8? Decide after the answer-key test. Start with Gemma 4 through the Gemini API (2026-11-28); Gemini Flash is also a candidate.
- [x] Does a full episode fit in one Pass 1 call, or do we need window mode? Window mode (decided 2026-11-28).
- [ ] Window size and the long-topic rule ("about half a window" is a starting guess).
- [ ] How close must a topic boundary be to count as correct? ±3 sentences is a starting guess.
- [ ] Resolve references for every moment, or only those Stage 3 considers (lazy option)?
- [ ] Exact Pydantic code for all three passes.
- [ ] Confirm every item marked **New** with the team.
