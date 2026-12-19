"""Run Stage 5 (edit plan) on one episode.

    python -m app.edit.run data/episodes/<episode_id> [--from scorer|direct] [--no-title]

Reads the accepted clips of one Stage 3 architecture:
  scorer  (architecture 1)  stage3/clips.json
  direct  (architecture 2)  stage3/direct/clips.json
plus the Stage 1 transcript and, if present, stage0/source.json (the source video and the
offset of a test window). Writes readable UTF-8 JSON under <episode>/stage5/<architecture>/:
  CLIP01.json ...     one edit plan per clip (pieces, captions, title, notes)
  index.json          small table: clip ID, title, duration, file
  model_calls.json    every title prompt and answer
"""

import argparse
import json
import sys
from pathlib import Path

from app.builder.run import load_episode
from app.edit.plan import LLMTitler, plan_clip
from app.llm import LLMRateLimitError, call_model
from app.records import RecordingAsk, write_json
from app.closed import ensure_open
from app.schemas.builder import BuiltClip

CLIPS_FILES = {"scorer": Path("stage3") / "clips.json",
               "direct": Path("stage3") / "direct" / "clips.json"}


def read_source(folder: Path) -> tuple[str | None, float]:
    """(source video, video offset) from stage0/source.json; (None, 0.0) when it is missing."""
    path = folder / "stage0" / "source.json"
    if not path.is_file():
        return None, 0.0
    source = json.loads(path.read_text(encoding="utf-8-sig"))
    window = source.get("window") or {}
    return source.get("video_for_render"), float(window.get("start") or 0.0)


def run_edit_plan(folder, architecture: str = "scorer", title: bool = True, ask=None) -> dict:
    folder = Path(folder)
    ensure_open(folder, f"stage5-{architecture}")
    clips_path = folder / CLIPS_FILES[architecture]
    if not clips_path.is_file():
        raise SystemExit(f"no Stage 3 clips at {clips_path}; run Stage 3 first")
    clips = [BuiltClip.model_validate(c)
             for c in json.loads(clips_path.read_text(encoding="utf-8"))["clips"]]
    data = load_episode(folder)
    video, offset = read_source(folder)
    out = folder / "stage5" / architecture
    recorder = RecordingAsk(ask or call_model, "title")
    titler = LLMTitler(recorder) if title else None

    index, stopped = [], None
    for clip in clips:
        try:
            plan = plan_clip(clip, data.sentences, architecture, video, offset, titler)
        except LLMRateLimitError as exc:
            stopped = f"stopped at {clip.clip_id}: model rate limit ({exc})"
            break
        write_json(out / f"{clip.clip_id}.json", plan.model_dump())
        index.append({"clip_id": plan.clip_id, "title": plan.title, "duration": plan.duration,
                      "file": f"{clip.clip_id}.json", "notes": len(plan.notes)})
    write_json(out / "model_calls.json", recorder.calls)
    path = write_json(out / "index.json", {"episode_id": data.episode_id,
                                           "architecture": architecture, "stopped": stopped,
                                           "clips": index})
    return {"plans": len(index), "stopped": stopped, "path": str(path)}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Stage 5: edit plan for each Stage 3 clip")
    parser.add_argument("episode")
    parser.add_argument("--from", dest="architecture", choices=sorted(CLIPS_FILES), default="scorer")
    parser.add_argument("--no-title", action="store_true")
    args = parser.parse_args(argv)
    result = run_edit_plan(args.episode, args.architecture, not args.no_title)
    print(f"{result['plans']} edit plans -> {result['path']}")
    if result["stopped"]:
        print(result["stopped"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
