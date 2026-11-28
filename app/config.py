"""Pipeline numbers in one place. See docs/decisions.md for why each value was chosen."""

# Stage 2
CHARS_PER_TOKEN = 2.0  # measured: mixed Arabic/English ~2.1 characters per Gemma token
PASS1_WINDOW_TOKENS = 16_000  # transcript tokens per Pass 1 window
LONG_TOPIC_FRACTION = 0.5  # close an unfinished segment longer than this part of a window
PASS2_CONTEXT_SENTENCES = 3
PASS2_WORKERS = 2

# Stage 3
STAGE3_MAX_CANDIDATES = 20
TRIM_MIN_SECONDS = 1.0  # silence or music longer than this is trimmed
TRIM_KEEP_SECONDS = 0.3  # how much of a trimmed pause is kept
MAX_CONTEXT_EXTENSION_SECONDS = 20.0
CORE_PASS_MARK = 3  # every core criterion must score at least this (1-5)
REACTIONS_WEIGHT = 2
