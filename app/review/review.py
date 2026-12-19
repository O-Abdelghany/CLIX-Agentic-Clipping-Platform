"""Stage 7: a person approves, rejects or adjusts each rendered clip, then exports the approved ones.

Files (Stage 7 writes only <episode>/stage7/<architecture>/):
  decisions.json        per clip: approved / rejected / adjusted, shifts, the video to use, note
  adjusted/CLIP01.json  the edit plan after a person moved the start or end (+ .mp4, .ass)
  final/01_CLIP02.mp4   the approved videos, in Stage 3's order, + final/list.json (titles)

Adjusting: the person moves the main part's start and end by some seconds. Shifts are always
measured from the ORIGINAL Stage 5 plan, so adjusting twice never drifts. Captions are rebuilt
from the Stage 1 words; the cold open and the title stay as they were.
"""

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from app.builder.run import load_episode
from app.edit.plan import caption_cues
from app.records import write_json
from app.render.render import download_section, run_ffmpeg
from app.render.run import render_plan
from app.schemas.edit import EditPlan, Piece
from app.schemas.stage1 import Sentence

ACTIONS = {"approve": "approved", "reject": "rejected", "adjust": "adjusted"}
MIN_MAIN_SECONDS = 1.0


def _r(x: float) -> float:
    return round(x, 3)


def shift_plan(plan: EditPlan, sentences: list[Sentence], start_shift: float,
               end_shift: float) -> EditPlan:
    """A new plan whose main part starts `start_shift` s and ends `end_shift` s later (negative =
    earlier), kept inside the episode. Raises ValueError when the main part would vanish."""
    main = plan.pieces[-1]
    last = max((s.end for s in sentences), default=main.episode_end)
    start = max(0.0, main.episode_start + start_shift)
    end = min(last, main.episode_end + end_shift)
    if end - start < MIN_MAIN_SECONDS:
        raise ValueError(f"the main part would be {end - start:.1f} s long; move the start or end less")
    pieces, out = [], 0.0
    for p in plan.pieces[:-1] + [main.model_copy(update={"episode_start": start, "episode_end": end})]:
        length = p.episode_end - p.episode_start
        pieces.append(Piece(kind=p.kind, episode_start=_r(p.episode_start), episode_end=_r(p.episode_end),
                            video_start=_r(p.episode_start + plan.video_offset),
                            video_end=_r(p.episode_end + plan.video_offset),
                            out_start=_r(out), out_end=_r(out + length)))
        out += length
    note = f"adjusted by a person: start {start_shift:+g} s, end {end_shift:+g} s"
    return plan.model_copy(update={"pieces": pieces, "duration": pieces[-1].out_end,
                                   "captions": caption_cues(pieces, sentences),
                                   "notes": plan.notes + [note]})


# ---------------- files ----------------

def _dirs(folder, architecture):
    folder = Path(folder)
    return (folder, folder / "stage5" / architecture, folder / "stage6" / architecture,
            folder / "stage7" / architecture)


def _read(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def _rel(folder: Path, path: Path) -> str:
    return path.relative_to(folder).as_posix()


def review_items(folder, architecture: str = "scorer") -> list[dict]:
    """One row per rendered clip, in Stage 3's order, with the video a person should watch."""
    folder, _, s6, s7 = _dirs(folder, architecture)
    decisions = _read(s7 / "decisions.json", {})
    items = []
    for row in _read(s6 / "index.json", {"clips": []})["clips"]:
        d = decisions.get(row["clip_id"], {})
        video = d.get("video") or (_rel(folder, s6 / row["file"]) if row.get("status") == "ok" else None)
        items.append({"clip_id": row["clip_id"], "title": row.get("title"),
                      "duration": row.get("duration"), "render": row.get("status"),
                      "error": row.get("error"), "video": video,
                      "decision": d.get("decision"), "start_shift": d.get("start_shift", 0.0),
                      "end_shift": d.get("end_shift", 0.0), "note": d.get("note")})
    return items


def decide(folder, architecture: str, clip_id: str, action: str, start_shift: float = 0.0,
           end_shift: float = 0.0, note: str | None = None, runner=run_ffmpeg,
           downloader=download_section) -> dict:
    """Save a person's decision. "adjust" re-plans and re-renders first; if that render fails,
    nothing is saved and the result has an "error". Raises ValueError for an unknown clip/action."""
    folder, s5, s6, s7 = _dirs(folder, architecture)
    if action not in ACTIONS:
        raise ValueError(f"unknown action {action!r}; use one of {sorted(ACTIONS)}")
    known = {i["clip_id"]: i for i in review_items(folder, architecture)}
    if clip_id not in known:
        raise ValueError(f"{clip_id} is not a rendered clip of this episode")
    decisions = _read(s7 / "decisions.json", {})
    old = decisions.get(clip_id, {})
    record = {"decision": ACTIONS[action], "start_shift": old.get("start_shift", 0.0),
              "end_shift": old.get("end_shift", 0.0), "video": known[clip_id]["video"],
              "note": note if note is not None else old.get("note"),
              "time": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if action == "adjust":
        original = EditPlan.model_validate_json((s5 / f"{clip_id}.json").read_text(encoding="utf-8"))
        adjusted = shift_plan(original, load_episode(folder).sentences, start_shift, end_shift)
        out = s7 / "adjusted"
        write_json(out / f"{clip_id}.json", adjusted.model_dump())
        result = render_plan(adjusted, out, runner, downloader, name=clip_id)
        if result["status"] != "ok":
            return {"clip_id": clip_id, "error": result["error"]}
        record.update(start_shift=float(start_shift), end_shift=float(end_shift),
                      video=_rel(folder, out / result["file"]))
    decisions[clip_id] = record
    write_json(s7 / "decisions.json", decisions)
    return {"clip_id": clip_id, **record}


def export_approved(folder, architecture: str = "scorer") -> dict:
    """Copy the approved videos to stage7/<architecture>/final/ with their titles."""
    folder, s5, _, s7 = _dirs(folder, architecture)
    final = s7 / "final"
    if final.is_dir():
        shutil.rmtree(final)  # only our own export folder: it always mirrors the current decisions
    final.mkdir(parents=True)
    listing = []
    for item in review_items(folder, architecture):
        if item["decision"] != "approved" or not item["video"]:
            continue
        name = f"{len(listing) + 1:02d}_{item['clip_id']}.mp4"
        shutil.copyfile(folder / item["video"], final / name)
        plan_path = s7 / "adjusted" / f"{item['clip_id']}.json"
        if item["start_shift"] == 0 and item["end_shift"] == 0 or not plan_path.is_file():
            plan_path = s5 / f"{item['clip_id']}.json"
        plan = _read(plan_path, {})
        listing.append({"file": name, "clip_id": item["clip_id"], "title": plan.get("title"),
                        "duration": plan.get("duration"), "note": item["note"]})
    write_json(final / "list.json", {"episode_id": folder.name, "architecture": architecture,
                                     "clips": listing})
    return {"exported": len(listing), "folder": str(final)}
