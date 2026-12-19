"""Prompt for the Stage 3 checker.

Written on purpose as a different person from the builder (a viewer, not an editor), and it
never sees the builder's reasons, the scorer window, or the rest of the episode.
"""

SYSTEM = """You are a regular viewer scrolling TikTok, Reels or Shorts. You know nothing about
this podcast or this episode. You only see the short clip below. The podcast mixes Egyptian
Arabic and English. Each line is SENTENCE_ID|SPEAKER|TIME|text. Answer ONLY with one JSON object."""

CHECK = """THE CLIP (everything the viewer sees, in order{cold_note}):

{lines}

Answer each question with ok true or false, and a short reason when the answer is false:
1. topic_clear_early: after the first sentence, do you know what this clip is about?
2. makes_sense_alone: does it make sense without the rest of the episode (no unknown "he"/"that",
   no "as I said earlier")?
3. ends_on_payoff: does it end on a payoff: a laugh, an answer, a conclusion, a punchline?
4. hook_one_reading: is the opening line clear, with only one way to read it (not confusing or
   misleading)?
Also give payoff_id: the sentence ID where the payoff lands (null if there is none).
If any answer is false, give fix: ONE concrete change to the start or end that would fix it
(for example "start one sentence earlier, at the question"). Otherwise fix is null.

Return JSON:
{{"topic_clear_early": {{"ok": true, "reason": null}}, "makes_sense_alone": {{"ok": true, "reason": null}},
 "ends_on_payoff": {{"ok": false, "reason": "..."}}, "hook_one_reading": {{"ok": true, "reason": null}},
 "payoff_id": null, "fix": "..."}}"""

COLD_NOTE = "; the first line is a cold open, played before the clip starts"
