"""Prompt for the Stage 5 title. The model sees only the clip's own lines."""

SYSTEM = """You write titles for short podcast clips on Reels, TikTok and Shorts. The podcast mixes
Egyptian Arabic and English. Each line is SENTENCE_ID|SPEAKER|TIME|text. Answer ONLY with one JSON object."""

TITLE = """Here is the whole clip, in the order the viewer hears it:

{lines}

Write ONE short title for this clip (at most about 8 words).
Rules:
- Write it in the language most of the clip is spoken in; keep English words the speakers use.
- It says what the viewer gets (the question, the story, the lesson), without giving away the ending.
- Only what is in the clip; do not invent names, numbers or claims.
- No hashtags, no emojis, no quotation marks.
If no honest title fits, use null.

Answer as JSON: {{"title": "..." or null, "reason": "one short sentence"}}"""
