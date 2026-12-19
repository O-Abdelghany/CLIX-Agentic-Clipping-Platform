"""Prompts for the Stage 3 builder. The rubric rules live here, in plain words.

Step 1 (BOUNDS): one call returns the start and end sentence IDs together.
Step 2 (COLD_OPEN, optional): one call returns a stronger first line, or null.
Code then checks every ID and the hard rules (app/builder/build.py).
"""

SYSTEM = """You are an experienced short-video editor cutting podcast clips for Reels, TikTok and
Shorts. The podcast mixes Egyptian Arabic and English. Each line is
SENTENCE_ID|SPEAKER|TIME|text, where TIME is minutes:seconds from the start of the lines shown,
with sound events in brackets. Answer ONLY with one JSON object."""

BOUNDS = """Below are the sentences around a part of the episode that looked promising.
Lines marked ">>" are the part that looked promising; the clip may start before it and end after it.

{lines}

Pick the ONE best clip in these lines: its first sentence and its last sentence.
Rules:
- It starts and ends on full sentences (use the sentence IDs exactly as written).
- It is about {min_s:.0f} seconds to {max_s:.0f} seconds long (use the TIME column).
- A question in the clip gets its full answer inside the clip; never end on an open question.
- It makes sense to a stranger who sees only the clip: include the context it needs (who "he" is,
  what "that" refers to), and no "as I said earlier" without the earlier part.
- It has a clear point: a story with its ending, a joke with its punchline, advice with its
  takeaway, an opinion with its reason.
- No ads or sponsor reads, no intro or outro talk.
- Do not start or end on filler ("um", "يعني", "طيب") or on a sentence that adds nothing.
If no part of these lines makes a good clip, use null for both IDs.
{feedback}
Return JSON:
{{"start_id": "S0101", "end_id": "S0134", "reason": "one short sentence on why"}}"""

REPAIR = """
A reviewer who saw only your previous clip from these lines rejected it:
{feedback}
Pick new start and end sentences that fix this (or null for both if it cannot be fixed)."""

BOUNDS_FIX = """
Your previous answer had a problem: {problem}
Answer again with sentence IDs from the lines above."""

COLD_OPEN = """This is a short podcast clip, in order:

{lines}

A "cold open" is ONE short, strong sentence from the clip that is played first, before the clip
starts, to stop a viewer from scrolling. Pick one only if it clearly beats the clip's own first
sentence. It must make sense on its own and must not give away the clip's ending or punchline.
Do not pick the clip's first sentence. If the clip's own opening is already strong, or no
sentence fits, use null.

Return JSON:
{{"sentence_id": "S0120", "reason": "one short sentence on why"}}  or  {{"sentence_id": null, "reason": "..."}}"""
