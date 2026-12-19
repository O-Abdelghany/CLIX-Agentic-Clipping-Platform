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

# Stage 3 builder (team plan, Stage 3 design). First guesses; easy to change.
BUILDER_CONTEXT_SECONDS = 150.0  # sentences this far before and after the scorer window go to the model
BUILDER_TOP_WINDOWS = 10  # how many top scorer windows per episode become clips
CLIP_MIN_SECONDS = 30.0
CLIP_MAX_SECONDS = 180.0
COLD_OPEN_MAX_SECONDS = 15.0  # a cold open is one short line
EDGE_PAD_SECONDS = 0.15  # kept before the first word and after the last word when trimming edges
BUILDER_SHOW_PAUSE_SECONDS = 1.5  # shorter silence/music events are not shown to the model

# Stage 3 checker (team plan, Stage 3 design). First guesses; easy to change.
CHECKER_MAX_REPAIR_ROUNDS = 2  # a failed clip goes back to the builder at most this many times
CHECKER_PAYOFF_EARLIEST = 0.3  # a payoff in the first 30% of the clip means the rest is after the point
CHECKER_DUPLICATE_OVERLAP = 0.5  # two accepted clips sharing more than this of the shorter one = same moment

# Stage 3 architecture 2 ("direct"): the LLM reads big chunks and returns clips itself. First guesses.
DIRECT_CHUNK_SECONDS = 1200.0  # 20 minutes of Stage 1 sentences per model call
DIRECT_CHUNK_OVERLAP_SECONDS = 180.0  # chunks overlap so a clip on a chunk edge is not lost
DIRECT_MAX_CLIPS_PER_CHUNK = 5

# Stage 5 edit plan. First guesses; easy to change.
CAPTION_MAX_WORDS = 4  # words shown at once (short-video captions are usually 2-4 words)
CAPTION_MAX_SECONDS = 2.5  # a caption is split when it would stay on screen longer than this
CAPTION_BREAK_PAUSE_SECONDS = 0.6  # a pause this long between two words starts a new caption
EDIT_LAYOUT = "fit_blur"  # 9:16 framing: "fit_blur" (whole picture + blurred background) or "center_crop"

# Stage 6 render. First guesses; easy to change.
RENDER_WIDTH = 1080
RENDER_HEIGHT = 1920
RENDER_FPS = 30
RENDER_CRF = 20  # x264 quality (lower = better and bigger)
RENDER_FONT = "Arial"  # must have Arabic letters; Arial ships with Windows. Free option: "Noto Sans Arabic"
RENDER_CAPTION_SIZE = 72
RENDER_TITLE_SIZE = 64
RENDER_CAPTION_MARGIN = 420  # px from the bottom, above the app buttons of TikTok/Reels
RENDER_DOWNLOAD_MARGIN_SECONDS = 2.0  # extra seconds downloaded around a clip from a URL
# yt-dlp format: video up to 1080p + the ORIGINAL audio track (YouTube may serve AI-dubbed audio)
RENDER_VIDEO_FORMAT = ("bv*[height<=1080]+ba[format_note*=original]/"
                       "bv*[height<=1080]+ba[format_note*=Default]/bv*[height<=1080]+ba/b")
