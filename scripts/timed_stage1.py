"""Run Stage 1 on an episode that already has stage0/, printing how long each tool takes.

    python scripts/timed_stage1.py <episode_id> [--local-whisper] [--no-speakers] [--speakers N]

Same work as `python -m app.run --id <episode_id>`; only adds timings (written to
episodes/<id>/stage1_timings.json). Transcript, speakers, pitch and laughter/music run at
the same time, so their times overlap and add up to more than "total".
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import run  # noqa: E402
from app.preprocessing import pitch  # noqa: E402
from app.stage1 import build, sound_events, speakers, transcribe, validate  # noqa: E402

TIMES: dict[str, float] = {}


def timed(owner, name, label):
    real = getattr(owner, name)

    def wrapper(*args, **kwargs):
        start = time.monotonic()
        try:
            return real(*args, **kwargs)
        finally:
            TIMES[label] = TIMES.get(label, 0.0) + time.monotonic() - start
            print(f"[timing] {label}: {TIMES[label]:.0f} s", flush=True)
    setattr(owner, name, wrapper)


def main(argv):
    episode = argv[0]
    local = "--local-whisper" in argv
    use_speakers = "--no-speakers" not in argv
    timed(build, "decode_audio", "decode audio")
    timed(build, "silence_events", "silence")
    timed(transcribe, "transcribe_groq", "transcribe (Groq large-v3)")
    timed(transcribe, "transcribe_local", "transcribe (local large-v3)")
    timed(speakers, "diarize", "speakers (pyannote local)")
    timed(speakers, "diarize_cloud", "speakers (pyannoteAI cloud)")
    timed(sound_events, "detect", "laughter/music (PANNs)")
    timed(pitch, "pitch_track", "voice pitch (pYIN)")
    timed(pitch, "analyze_pitch", "voice pitch (keep spoken words)")
    timed(build, "build_episode", "build files")
    timed(validate, "validate", "checks")
    run.load_env()
    start = time.monotonic()
    folder, report = run.stage1(episode, language=None, prompt=transcribe.MIXED_PROMPT, local=local,
                                    speakers=use_speakers,
                                    num_speakers=int(argv[argv.index("--speakers") + 1]) if "--speakers" in argv else None)
    TIMES["total"] = time.monotonic() - start
    (Path("episodes") / episode / "stage1_timings.json").write_text(
        json.dumps({k: round(v, 1) for k, v in TIMES.items()}, indent=1), encoding="utf-8")
    fails = [c for c in report["checks"] if c["status"] not in ("pass", "ok")]
    print(f"Stage 1 total {TIMES['total']:.0f} s; checks not passing: {len(fails)}")
    for c in report["checks"]:
        print(f"  {c['number']:>2} {c['status']:<8} {c['check']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
