"""Prompt for Stage 3 scoring (rubric v2, MDs/Stage 3 clip-building criteria.md).

One call per candidate clip: six scores with evidence, the title, and the cold-open choice.
Code checks the IDs and applies the rules (pass mark, cold-open eligibility, totals).
"""

SYSTEM = """You are a short-video editor judging podcast clips for Reels, TikTok and Shorts.
The podcast mixes Egyptian Arabic and English. Each line is SENTENCE_ID|SPEAKER|text, with
sound events in brackets. Answer ONLY with one JSON object. Every score needs evidence:
a sentence ID or a short exact quote."""

SCORE_CLIP = """CLIP CANDIDATE from segment "{segment_title}" ({segment_summary})
Moment type: {moment_type}. Stage 2 says the viewer gains: {value}
Clip length after edits: {duration:.0f} s. Edits: {edits}

CLIP LINES (exactly what the viewer hears, in order):
{lines}

STAGE 2 HINTS (descriptions, not scores):
- Hook candidates: {hooks}
- Context problems: {flags}
- Voice energy of {speaker}: average at the {energy_avg} percentile of their own voice, peak at the {energy_peak} percentile
- Reactions: {reactions}
{feedback}
Score each criterion 1-5 (1 = bad, 3 = acceptable, 5 = excellent):
CORE
- hook: does the FIRST sentence grab a viewer scrolling past, and do the first ~30 seconds stay engaging?
- self_contained: does it make sense with no earlier context and stay on one topic? Red flags: "as I said earlier", unexplained "he"/"that".
- value: does the viewer get an insight, advice, a surprising fact, or a strong opinion?
- complete: a setup AND a separate landing that fits the type (a single remark has neither) (story: the ending; joke: the punchline; advice: the takeaway; opinion: claim plus reason; debate: a point and a response). Not left hanging.
BOOSTERS (absence is not a failure; a flat voice with great content is fine)
- energy: how lively the delivery is.
- reactions: laughter, "wow", gasps, challenges, or a quiet serious response.

Cold open: only if the natural opening is weak (hook < 3), you may pick ONE of these
sentences to play first: {cold_open_options}. Then also score the hook as it would be with
that sentence first ("cold_open_hook"). Otherwise use null for both.

Title: a short, catchy title in the language most of the clip is spoken in, that matches
exactly what the clip delivers (no promises the clip does not keep).
{bounds_rule}
Return JSON:
{{"hook": {{"score": 4, "evidence": "S0415: ..."}}, "self_contained": {{...}}, "value": {{...}},
 "complete": {{...}}, "energy": {{...}}, "reactions": {{...}},
 "cold_open_id": null, "cold_open_hook": null, "title": "...",
 "notes_for_stage4": "anything a reviewer should check, or null"{bounds_fields}}}"""

FEEDBACK = """
FEEDBACK FROM THE CLIP REVIEWER (round {round}): {feedback}
Fix what the feedback asks if it can be fixed by changing the cut points or the title."""

BOUNDS_RULE = """To change the cut points, give new_start_id / new_end_id (full sentences from the
episode near the current clip); use null to keep them."""
BOUNDS_FIELDS = """, "new_start_id": null, "new_end_id": null"""
