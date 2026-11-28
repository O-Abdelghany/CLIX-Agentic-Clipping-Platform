# CLIX: What Stage 1 must deliver

Nov 26, 2026 · @ammar

## The basic idea

Stage 1 **measures** what is in a podcast episode and does not interpret it. It delivers one set of files per episode that Stage 2 can read.

```text
Podcast episode → Stage 1 (measure) → output files → Stage 2 (understand)
```

| Stage 1 does | Stage 1 does not do |
| --- | --- |
| Write down the words and their times | Find topics or topic segments |
| Say who speaks when | Find moments, questions or answers |
| Measure loudness, speaking speed and pitch variation | Flag ads |
| Detect laughter, silence and music | Trim silence or cut clips |
| Merge its own processing chunks | Score or rank anything |

Stage 1 may cut the audio into **chunks** (short pieces a tool can process). Chunks are temporary, so the delivery must be merged.

Status labels used below: **Agreed** and **Proposed** come from the project checkpoint. **Note** is a risk recorded in the checkpoint. **New** is a suggestion that the team still needs to confirm.

## Rules for every output

All files must describe the same episode on the same clock, even if different tools produced them.

| Rule | Example | Why it matters | Status |
| --- | --- | --- | --- |
| One clock, in seconds from the start of the episode | A chunk starts at 600 s, so its second 5 is 605.0 | All outputs must line up | Agreed |
| Every item has a start, an end and a confidence score (0 to 1) | `"confidence": 0.93` | Later stages see how sure the tool was | Agreed |
| If a tool gives no confidence, write `null` (no value) | `"confidence": null` | An invented score is misleading | New |
| Deliver one merged result for the whole episode | One `transcript.json`, not one per chunk | Stage 2 reads the whole episode | New |
| One person keeps one speaker ID | `SPK1` at minute 2 and at minute 110 | Reactions and voice averages depend on it | Note |
| No sentence is broken or repeated where chunks meet | A sentence crossing 600 s appears once, complete | Clips must start and end on full sentences | New |
| Join an event that a chunk edge split | Laughter from 598.9 to 601.2 is one event | Two halves look like two reactions | New |
| Give unique IDs after merging | Sentences `S0001`, events `E0001` | Stage 2 answers using IDs | New |

## Files to deliver

Each episode gets one folder, with raw Stage 1 data kept in separate files (**Proposed**). The file names are **New**.

```text
episode_001/
└── stage1/
    ├── episode.json      # episode ID, length, tools used, chunk edges
    ├── transcript.json   # sentences and words
    ├── speakers.json     # who speaks when
    ├── voice.json        # voice measurements
    └── events.json       # laughter, silence, music
```

`episode.json` is also **New**. It lists the times where chunks met, so you know exactly where to check the merge.

```json
{
  "episode_id": "episode_001",
  "duration": 7215.4,
  "tools": {"transcription": "tool name and version"},
  "chunk_edges": [600.0, 1200.0, 1800.0]
}
```

If a tool handles chunking internally and does not report the edges, `chunk_edges` can be empty.

## The four outputs

Stage 1 must deliver a transcript, speaker turns, a voice curve and sound events. All example values below are made up.

### 1. Transcript: `transcript.json`

One record per complete sentence, including the time of each word.

| Field | Meaning | Status |
| --- | --- | --- |
| `sentence_id` | Unique, in time order | New |
| `speaker_id` | Who said it (combined from speaker labeling) | New |
| `start`, `end` | Sentence times | Agreed |
| `text` | The words as spoken | Agreed |
| `language` | Arabic or English (`mixed` for both is New) | Agreed |
| `confidence` | 0 to 1 | Agreed |
| `words` | Each word with its times and confidence | Agreed |

```json
{
  "sentence_id": "S0412",
  "speaker_id": "SPK2",
  "start": 928.4,
  "end": 931.9,
  "text": "وبعدين الـ startup دي قفلت",
  "language": "mixed",
  "confidence": 0.88,
  "words": [
    {"text": "وبعدين", "start": 928.4, "end": 929.0, "confidence": 0.93},
    {"text": "الـ", "start": 929.1, "end": 929.3, "confidence": 0.80},
    {"text": "startup", "start": 929.4, "end": 930.1, "confidence": 0.84},
    {"text": "دي", "start": 930.2, "end": 930.5, "confidence": 0.91},
    {"text": "قفلت", "start": 930.7, "end": 931.9, "confidence": 0.90}
  ]
}
```

**Test mixed speech carefully.** If the team uses WhisperX, its [README](https://raw.githubusercontent.com/m-bain/whisperX/v3.8.6/README.md) says some words get no timing. This happens when their characters are not in the alignment model's dictionary. English words inside Arabic sentences may be affected. Keep such words, set their times to `null`, and report them (**New**).

**Why it is needed:** Stage 2 reads the text. Stage 3 must start and end clips on full sentences.

### 2. Speaker turns: `speakers.json`

A turn is one stretch of time in which a person speaks.

| Field | Meaning | Status |
| --- | --- | --- |
| `turn_id` | Unique ID | New |
| `speaker_id` | Same person, same ID | Note |
| `start`, `end` | Turn times | Agreed |
| `confidence` | 0 to 1, or `null` | Agreed |

Overlaps must be included (**Agreed**). Show them as separate turns whose times cross (**New**):

```json
[
  {"turn_id": "T0101", "speaker_id": "SPK2", "start": 925.0, "end": 934.5, "confidence": 0.95},
  {"turn_id": "T0102", "speaker_id": "SPK1", "start": 933.8, "end": 936.0, "confidence": null}
]
```

**Why it is needed:** Stage 2 must know who asked, who answered and who reacted.

### 3. Voice curve: `voice.json`

About one measurement per second for each speaker while speaking.

| Field | Meaning | Status |
| --- | --- | --- |
| `speaker_id`, `start`, `end` | Who and when | Agreed |
| `loudness` | How loud the voice is | Agreed |
| `speaking_speed` | How fast the person talks | Agreed |
| `pitch_variation` | How much the voice moves up and down | Agreed |
| `confidence` | 0 to 1, or `null` | Agreed |
| `speaker_averages` | Each speaker's usual values over the whole episode | Proposed |
| `units` | The unit used for each measurement | New |

```json
{
  "units": {"loudness": "dBFS", "speaking_speed": "words/second", "pitch_variation": "semitones"},
  "speaker_averages": {
    "SPK2": {"loudness": -23.0, "speaking_speed": 2.4, "pitch_variation": 2.1}
  },
  "points": [
    {"speaker_id": "SPK2", "start": 928.0, "end": 929.0, "loudness": -19.5,
     "speaking_speed": 3.1, "pitch_variation": 3.0, "confidence": null}
  ]
}
```

**Why it is needed:** It shows when a speaker is livelier than their own normal voice.

### 4. Sound events: `events.json`

Laughter, silence and music-only stretches.

| Field | Meaning | Status |
| --- | --- | --- |
| `event_id` | Unique ID | New |
| `type` | `laughter`, `silence` or `music` | Agreed |
| `start`, `end` | Event times | Agreed |
| `confidence` | 0 to 1, or `null` | Agreed |
| `speaker_id` | Who laughed, or `null` if unknown | Proposed |

```json
[
  {"event_id": "E0057", "type": "laughter", "start": 932.1, "end": 934.5,
   "speaker_id": "SPK2", "confidence": 0.77},
  {"event_id": "E0058", "type": "silence", "start": 936.0, "end": 939.2,
   "speaker_id": null, "confidence": null}
]
```

Report each silence with its real length and do not trim it (**New**). The trimming limit is still open, and Stage 3 applies it.

**Why it is needed:** Stage 2 links reactions to the lines that caused them. Stage 3 uses silence and music times for editing.

**Optional later:** faces and camera shots, for vertical cropping and facial reactions (**Agreed** as optional).

## Comparison checklist

Stage 1 is done when all four outputs exist on one clock and a 5-minute check by ear passes (**Proposed**). Test one episode, and pick 5 minutes with Arabic–English switching, overlapping speech and laughter (**New**). Rows 13–15 cover the checkpoint's ear check: timing, language tags and who laughed.

| # | Check | How | Result |
| --- | --- | --- | --- |
| 1 | All five files exist and open as valid JSON | Code | Not checked |
| 2 | Every record has all its required fields | Code | Not checked |
| 3 | Times are inside the episode, and each end is after its start | Code | Not checked |
| 4 | IDs are unique, and sentences are in time order | Code | Not checked |
| 5 | Confidence is between 0 and 1, or `null` | Code | Not checked |
| 6 | Every `speaker_id` used in other files exists in `speakers.json` | Code | Not checked |
| 7 | Word times fall inside their sentence times | Code | Not checked |
| 8 | Words without times are counted and reported | Code | Not checked |
| 9 | Voice points come about every second during speech, with units stated | Code | Not checked |
| 10 | No sentence is repeated or broken at a chunk edge | Code and ear | Not checked |
| 11 | No event is split at a chunk edge | Code | Not checked |
| 12 | One person keeps one ID at the start, middle and end | Ear | Not checked |
| 13 | Text and times match the audio | Ear | Not checked |
| 14 | Language tags are correct, including mixed speech | Ear | Not checked |
| 15 | Laughter is detected and given to the right person | Ear | Not checked |
| 16 | Silence and music events are real | Ear | Not checked |
| 17 | Overlapping speech shows the right speakers and times | Ear | Not checked |

## Points to agree with the Stage 1 team

Confirm every item marked **New**, then answer these questions together.

- [ ] Do we add `mixed` as a language value, and tag the language of each word too?
- [ ] Which tools give no confidence score?
- [ ] Which units do we use for loudness, speaking speed and pitch variation?
- [ ] What is the shortest silence to report?
- [ ] Can the laughter tool say who laughed? If not, how will we find out?
- [ ] Are all chosen tools free and open source, and how do they perform on mixed Arabic–English speech?
