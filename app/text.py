"""Text helpers. Used only for comparing text; the original text is always stored unchanged."""

import re
import unicodedata

# Arabic short vowels and other marks (tashkeel), superscript alef, and tatweel (the stretch line).
_ARABIC_MARKS = re.compile("[\u064B-\u0652\u0670\u0640]")


def normalize(text: str) -> str:
    """Lower-case, drop Arabic diacritics/tatweel and punctuation, collapse spaces."""
    text = _ARABIC_MARKS.sub("", text)
    text = "".join(ch for ch in text if not unicodedata.category(ch).startswith("P"))
    return " ".join(text.split()).casefold()
