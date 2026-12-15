"""Pipeline numbers in one place. See docs/decisions.md for why each value was chosen."""

# Stage 2
CHARS_PER_TOKEN = 2.0  # measured: mixed Arabic/English ~2.1 characters per Gemma token
PASS1_WINDOW_TOKENS = 16_000  # transcript tokens per Pass 1 window
LONG_TOPIC_FRACTION = 0.5  # close an unfinished segment longer than this part of a window
PASS2_CONTEXT_SENTENCES = 3
PASS2_WORKERS = 2
