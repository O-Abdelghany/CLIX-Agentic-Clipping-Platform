"""Prompt for Stage 3 architecture 2: the LLM reads a big chunk and returns clips directly.

Same rubric rules as the builder (app/builder/prompts.py), so the two architectures differ only in
HOW clips are found (scorer + builder vs. one reader), not in what a good clip is.
"""

from app.builder.prompts import SYSTEM  # same editor persona and line format as the builder

FIND = """Below is a {minutes:.0f}-minute part of a podcast episode.

{lines}

Find the best clips in this part, up to {max_clips}, best first. A part with no good clip gets an
empty list. For each clip give its first and last sentence, and optionally a cold open.
Rules for every clip:
- It starts and ends on full sentences (use the sentence IDs exactly as written).
- It is about {min_s:.0f} seconds to {max_s:.0f} seconds long (use the TIME column).
- A question in the clip gets its full answer inside the clip; never end on an open question.
- It makes sense to a stranger who sees only the clip: include the context it needs (who "he" is,
  what "that" refers to), and no "as I said earlier" without the earlier part.
- It has a clear point: a story with its ending, a joke with its punchline, advice with its
  takeaway, an opinion with its reason.
- No ads or sponsor reads, no intro or outro talk.
- Do not start or end on filler ("um", "يعني", "طيب") or on a sentence that adds nothing.
- Clips must not overlap each other.
Cold open (optional): ONE short, strong sentence from inside the clip, played first to stop a
viewer from scrolling. Only if it clearly beats the clip's own first sentence, makes sense alone,
and does not give away the ending. Otherwise null.
{feedback}
Return JSON:
{{"clips": [{{"start_id": "S0101", "end_id": "S0134", "cold_open_id": null, "reason": "one short sentence"}}]}}"""

FIX = """
Some clips in your previous answer had problems:
{problems}
Answer again with the whole list, using sentence IDs from the lines above."""

__all__ = ["SYSTEM", "FIND", "FIX"]
