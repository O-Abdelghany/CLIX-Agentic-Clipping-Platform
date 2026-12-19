"""Run Stage 6 (render) on one episode.

    python -m app.render.run data/episodes/<episode_id> [--from scorer|direct]

Reads every edit plan in <episode>/stage5/<architecture>/ and writes <episode>/stage6/<architecture>/:
  CLIP01.mp4 ...   the finished 9:16 videos
  CLIP01.ass ...   their caption files (readable text; open in any subtitle editor)
  index.json       per clip: ok or failed, the file, and the error if any
A clip that fails (no source video, download error, FFmpeg error) is recorded; the rest go on.
"""

import argparse
import json
import sys
from pathlib import Path

from app.records import write_json
from app.closed import ensure_open
from app.render.render import (download_section, ffmpeg_command, make_ass, resolve_source,
                               run_ffmpeg)
from app.schemas.edit import EditPlan


def render_plan(plan: EditPlan, out: Path, runner=run_ffmpeg, downloader=download_section,
                name: str | None = None) -> dict:
    """Render one plan into folder `out` as <name>.mp4 (+ .ass). Returns {"status": "ok", "file"}
    or {"status": "failed", "error"}; never raises."""
    name = name or plan.clip_id
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    try:
        src, base = resolve_source(plan, out / "source", downloader)
        ass_name, out_name = f"{name}.ass", f"{name}.mp4"
        (out / ass_name).write_text(make_ass(plan), encoding="utf-8")
        code, err = runner(ffmpeg_command(plan, str(Path(src).resolve()), base, ass_name,
                                          out_name), out)
        if code != 0 or not (out / out_name).is_file():
            raise RuntimeError(f"FFmpeg failed (exit {code}): {err.strip()}")
        return {"status": "ok", "file": out_name}
    except Exception as exc:  # one bad clip must not stop the others
        return {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}


def run_render(folder, architecture: str = "scorer", runner=run_ffmpeg,
               downloader=download_section) -> dict:
    folder = Path(folder)
    ensure_open(folder, f"stage6-{architecture}")
    plans_dir = folder / "stage5" / architecture
    index_path = plans_dir / "index.json"
    if not index_path.is_file():
        raise SystemExit(f"no edit plans at {plans_dir}; run Stage 5 first")
    out = folder / "stage6" / architecture
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for entry in json.loads(index_path.read_text(encoding="utf-8"))["clips"]:
        plan = EditPlan.model_validate_json((plans_dir / entry["file"]).read_text(encoding="utf-8"))
        row = {"clip_id": plan.clip_id, "title": plan.title, "duration": plan.duration}
        row.update(render_plan(plan, out, runner, downloader))
        rows.append(row)
    path = write_json(out / "index.json", {"episode_id": folder.name, "architecture": architecture,
                                           "clips": rows})
    return {"rendered": sum(r["status"] == "ok" for r in rows), "failed":
            sum(r["status"] == "failed" for r in rows), "path": str(path)}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Stage 6: render edit plans to 9:16 videos")
    parser.add_argument("episode")
    parser.add_argument("--from", dest="architecture", choices=["scorer", "direct"], default="scorer")
    args = parser.parse_args(argv)
    result = run_render(args.episode, args.architecture)
    print(f"{result['rendered']} rendered, {result['failed']} failed -> {result['path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
