"""Prompts for the Stage 2 model passes.

Rules every prompt follows (CLAUDE.md):
- The model answers with sentence IDs (S0412), never times. Code converts IDs to times.
- Empty answers are allowed: null or [] when the true answer is "none".
- Stage 2 describes; it never scores clip quality.
- The transcript mixes Egyptian Arabic and English. Titles and summaries are written in
  English so the whole team can read them; quoted phrases stay in the original language.
"""

COMMON = """You are analysing one podcast episode. The transcript mixes Egyptian Arabic and English.
Each transcript line is: SENTENCE_ID|SPEAKER|text
Answer ONLY with one JSON object, no other text. Refer to places only by sentence IDs
that appear in the lines you were given. When the true answer is "none", use null or [].
Write titles and summaries in English. Quote phrases exactly as spoken (do not translate them)."""


PASS1_WINDOW = """TASK: split this part of the episode into topic segments.

{memory}
A segment is one topic or one kind of talk (main topic, side story, ad or sponsor read,
intro, outro, other such as games or reading comments). About one segment per 3-5 minutes
of talk; a 2-hour episode has about 30. Segments must be in order, cover EVERY line below
exactly once, with no gaps and no overlaps: the first segment starts at {first_id}, each
next segment starts right after the previous one ends, the last one ends at {last_id}.
{unfinished_rule}
Return JSON:
{{"segments": [{{"start_id": "S0001", "end_id": "S0040", "title": "short title",
   "summary": "1-2 lines", "thread": "topic name or null",
   "kind": "main|tangent|ad|intro|outro|other", "unfinished": false}}],
 "entities": [{{"name": "Karim", "first_mention_id": "S0041", "intro": "one line"}}],
 "episode_summary": "2-3 lines about this part"}}

"thread" is a short topic name. Segments about the same topic share it (also across the
episode: reuse the thread names listed above when the topic returns). Use null for ads,
intro and outro. "entities" are people, companies or things that are mentioned again
later or referred to indirectly ("my brother", "that app"); list only NEW ones not above.

TRANSCRIPT:
{lines}"""

UNFINISHED_RULE = """This is not the end of the episode. If the last topic may continue after {last_id},
still end the last segment at {last_id} but set "unfinished": true on it."""

LAST_WINDOW_RULE = """This is the end of the episode: set "unfinished": false on every segment."""


PASS1_MERGE = """TASK: clean up the segment list of the whole episode. It was built in parts,
so a topic may be split at a part boundary, and one topic or person may have two names.

SEGMENTS (number. [kind] thread | title: summary):
{segments}

ENTITIES (name: intro):
{entities}

Return JSON:
{{"merge_with_next": [12],
 "thread_aliases": [{{"alias": "the delivery app", "canonical": "Tawseel"}}],
 "entity_aliases": [{{"alias": "my brother", "canonical": "Ahmed"}}],
 "episode_summary": "3-4 lines about the whole episode"}}

"merge_with_next": numbers of segments that are really the same continuous topic as the
NEXT segment (only direct neighbours). Use canonical names that appear in the lists above.
Use [] when nothing needs to change."""


PASS2_DETAIL = """TASK: describe what is clip-worthy in ONE segment. Describe only; do not judge quality.

EPISODE OVERVIEW (segments: id [kind] thread | title):
{skeleton}

ENTITIES (name, first mention, intro):
{entities}

THIS SEGMENT: {segment_id} "{title}", lines {start_id} to {end_id}.
Lines starting with "(context)" are from neighbouring segments: use them to understand,
but moments and questions must start and end inside {start_id}..{end_id}, except that a
moment may run into context lines when it clearly continues there.
Sound events are written after a line in brackets, e.g. [E0103 laughter: SPK1].

Return JSON:
{{"ad": false,
 "questions": [{{"question_id": "S0411", "answer_start_id": "S0412", "answer_end_id": "S0417"}}],
 "moments": [{{"type": "story|joke|advice|opinion|debate|fact",
   "start_id": "S0411", "end_id": "S0417", "confidence": 0.8,
   "parts": {{"setup": {{"start_id": "S0411", "end_id": "S0412"}},
             "point": {{"start_id": "S0413", "end_id": "S0416"}},
             "landing": {{"start_id": "S0417", "end_id": "S0417"}}}},
   "complete": true, "cut_at_start": false, "cut_at_end": false,
   "hook_candidates": [{{"sentence_id": "S0415", "why": "...", "makes_sense_alone": true,
                         "gives_away_answer": false}}],
   "value": "one line on what the viewer gains",
   "needs_context": [{{"phrase": "exact words", "sentence_id": "S0411", "points_to": null}}],
   "reactions": [{{"type": "laughter|wow|gasp|challenge|serious", "who": "SPK1",
                   "sentence_id": null, "event_id": "E0103", "trigger_ids": ["S0416"]}}]}}],
 "unresolved_references": [{{"ref_id": "R1", "phrase": "exact words", "sentence_id": "S0411"}}]}}

Meanings:
- "ad": true if this segment is an ad or sponsor read.
- questions: every real question and where its answer starts and ends; answer IDs null if
  the answer is not in these lines.
- moment: the smallest complete unit worth a short clip on its own: usually several
  sentences (often 20 seconds to 3 minutes), never a single remark. A strong single line
  is a hook candidate inside a moment, not a moment. "landing" depends on type:
  story = the ending, joke = the punchline, advice = the takeaway, opinion = claim plus
  reason, debate = a point and a response. Any part may be null if it is missing.
  "complete": false if it has no proper ending (e.g. interrupted). "cut_at_start" /
  "cut_at_end": true if the moment seems to continue before {start_id} / after {end_id}.
- hook_candidates: single sentences that would grab a viewer as the first line.
- needs_context: phrases a new viewer would not understand without earlier parts
  ("that company", "as I said"); "points_to" = the sentence ID that explains it if it is
  in these lines or the entity list, else null.
- reactions: laughter, "wow", gasps, challenges, or a quiet serious response, with the
  line(s) that caused them. Use event_id for bracketed events, sentence_id for spoken ones.
- unresolved_references: things referred to that are explained somewhere you cannot see.
Use [] for any list with nothing in it.

LINES:
{lines}"""


PASS2_FIX = """Your previous answer had these problems:
{problems}
Answer again with the full JSON, fixing them. Use only sentence IDs from the lines given."""


PASS3_LINK = """TASK: connect parts of the episode that refer to each other.

SEGMENTS (id [kind] thread | title: summary, lines first..last):
{segments}

ENTITIES (name, first mention, intro):
{entities}

UNRESOLVED REFERENCES (ref_id, sentence, phrase, segment):
{references}

QUESTIONS WHOSE ANSWER WAS NOT IN THEIR SEGMENT (question sentence, segment):
{questions}

SAME-THREAD SEGMENT PAIRS (possible "continues" links):
{candidates}

Return JSON:
{{"links": [
  {{"type": "refers_to", "source_id": "S0411", "target_id": "S0041", "ref_id": "R1", "confidence": 0.9}},
  {{"type": "answers", "source_id": "S0300", "target_id": "S0512", "confidence": 0.7}},
  {{"type": "sets_up", "source_id": "S0045", "target_id": "S0411", "confidence": 0.8}},
  {{"type": "continues", "source_segment": "SEG02", "target_segment": "SEG11", "confidence": 0.85}}]}}

Link types:
- refers_to: a later phrase points BACK to the sentence where the thing was introduced
  (source = the later sentence, target = the earlier one). Use the ref_id when it answers
  one of the unresolved references.
- answers: a question (source) is answered later (target = first answer sentence).
- sets_up: a setup ("we'll get to it") pays off later (source earlier, target later).
- continues: a topic returns in a later segment (segments, source earlier).
Only add links you are fairly sure of. Use [] if there are none."""
