"""Run Stage 3 on one episode, and revise clips with reviewer feedback.

    python -m app.stage3.run data/episodes/<episode_id>

Reads stage1/ and stage2/, writes stage3/:
    index.json          clips ranked: passing clips first, then by total score
    clips/CLIP01.json   one Clip record per file
    errors.json         candidates that were rejected or failed, with the reason
"""

import json
import sys
from pathlib import Path

from pydantic import TypeAdapter

from app.config import STAGE3_MAX_CANDIDATES
from app.llm import LLMRateLimitError, call_model
from app.schemas.stage2 import StageError
from app.schemas.stage3 import Clip
from app.stage2.prep import load_stage1
from app.stage2.store import load_episode_map
from app.stage3.build import MAX_ROUNDS, build_clip, select_candidates
from app.stage3.window import Stage3Context


def _write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def _load(episode_dir: Path):
    data, report = load_stage1(episode_dir)
    if not report.ok:
        raise ValueError("Stage 1 files have errors; run python -m app.stage2.prep first")
    emap = load_episode_map(episode_dir)
    details = [emap.segment(e.id) for e in emap.index]
    ctx = Stage3Context(data, emap.skeleton.segments, details)
    segments = {s.id: s for s in emap.skeleton.segments}
    return data, emap, details, ctx, segments


def _save(episode_dir: Path, clips: list[Clip], errors: list[StageError]) -> Path:
    out = episode_dir / "stage3"
    for old in (out / "clips").glob("CLIP*.json") if (out / "clips").is_dir() else []:
        if old.stem not in {c.clip_id for c in clips}:
            old.unlink()
    for c in clips:
        _write(out / "clips" / f"{c.clip_id}.json", c.model_dump(mode="json"))
    ranked = sorted(clips, key=lambda c: (c.status != "pass", -c.total))
    _write(out / "index.json", [{"clip_id": c.clip_id, "title": c.title, "status": c.status,
                                 "total": c.total, "duration": c.duration, "moment_id": c.moment_id,
                                 "round": c.round, "model": c.model,
                                 "file": f"clips/{c.clip_id}.json"} for c in ranked])
    _write(out / "errors.json", [e.model_dump() for e in errors])
    return out


def run_stage3(episode_dir, ask=call_model, max_candidates: int = STAGE3_MAX_CANDIDATES):
    episode_dir = Path(episode_dir)
    data, emap, details, ctx, segments = _load(episode_dir)
    built, errors = [], []
    for moment in select_candidates(details, max_candidates):
        try:
            clip, reason = build_clip(moment, ctx, segments[moment.segment_id],
                                      emap.skeleton.episode_id, ask)
        except LLMRateLimitError as exc:
            errors.append(StageError(step="quota", message=f"stopped scoring: {exc}. "
                                     "Clips built so far are saved; run again when the quota resets."))
            break
        if clip is None:
            errors.append(StageError(step=f"stage3 {moment.id}", message=reason))
        else:
            built.append(clip)
    built.sort(key=lambda c: (c.status != "pass", -c.total))
    clips = [c.model_copy(update={"clip_id": f"CLIP{n:02d}"}) for n, c in enumerate(built, start=1)]
    return _save(episode_dir, clips, errors), clips, errors


def load_clips(episode_dir) -> list[Clip]:
    folder = Path(episode_dir) / "stage3" / "clips"
    return [Clip.model_validate_json(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("CLIP*.json"))]


def revise_clips(episode_dir, feedback: dict[str, str], ask=call_model):
    """Rebuild the clips named in `feedback` (clip_id -> reviewer text). After MAX_ROUNDS
    rounds a clip is dropped (status fail): a long episode has other candidates."""
    episode_dir = Path(episode_dir)
    data, emap, details, ctx, segments = _load(episode_dir)
    moments = {m.id: m for d in details for m in d.moments}
    clips, errors = [], []
    for clip in load_clips(episode_dir):
        text = feedback.get(clip.clip_id)
        if not text:
            clips.append(clip)
            continue
        if clip.round >= MAX_ROUNDS:
            clips.append(clip.model_copy(update={"status": "fail", "flags": clip.flags + [
                f"dropped after {MAX_ROUNDS} review rounds"]}))
            continue
        if clip.moment_id not in moments or clip.segment_id not in segments:
            errors.append(StageError(step=f"stage3 revise {clip.clip_id}",
                                     message=f"moment {clip.moment_id} is no longer in Stage 2 "
                                     "(was Stage 2 run again?); clip kept as it was"))
            clips.append(clip)
            continue
        try:
            new, reason = build_clip(moments[clip.moment_id], ctx, segments[clip.segment_id],
                                     clip.episode_id, ask, feedback=text, round_no=clip.round + 1,
                                     clip_id=clip.clip_id)
        except LLMRateLimitError as exc:
            errors.append(StageError(step="quota", message=f"stopped revising: {exc}"))
            clips.append(clip)
            continue
        if new is None:
            errors.append(StageError(step=f"stage3 revise {clip.clip_id}", message=reason))
            clips.append(clip)
        else:
            clips.append(new)
    return _save(episode_dir, clips, errors), clips, errors


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: python -m app.stage3.run <episode folder>")
        return 2
    if getattr(sys.stdout, "reconfigure", None):
        sys.stdout.reconfigure(encoding="utf-8")
    folder, clips, errors = run_stage3(argv[0])
    print(f"Stage 3 written to {folder}: {sum(c.status == 'pass' for c in clips)} passing clip(s), "
          f"{len(clips)} scored, {len(errors)} rejected or failed.")
    for c in sorted(clips, key=lambda c: (c.status != "pass", -c.total))[:10]:
        print(f"  {c.clip_id} [{c.status}] total {c.total}, {c.duration:.0f}s, by {c.model}: {c.title}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
