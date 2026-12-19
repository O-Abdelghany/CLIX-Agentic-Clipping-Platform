"""Closed stages: a finished stage's saved output is kept and reused, never made again.

    python -m app.closed data/episodes/<episode_id> close stage1 stage3-scorer
    python -m app.closed data/episodes/<episode_id> open stage3-scorer     # allow re-running it
    python -m app.closed data/episodes/<episode_id>                        # list

The list lives in <episode>/closed.json, with the time and the files the stage had when it was
closed. A closed stage is skipped by the pipeline (its saved files are used as they are), and its
own command refuses to overwrite it. So you can change and re-run later stages as often as you
like without spending time or model quota on the closed ones.

Stage names (and the folder each one owns):
  stage1                      stage0/ + stage1/   (made by the team's Stage 1, outside this code)
  scorer                      stage3/scorer/
  stage3-scorer               stage3/input, builder, checker, clips.json   (architecture 1)
  stage3-direct               stage3/direct/                               (architecture 2)
  stage5-scorer, stage5-direct    stage5/<arch>/
  stage6-scorer, stage6-direct    stage6/<arch>/
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

STAGES = {
    "stage1": ["stage0", "stage1"],
    "scorer": ["stage3/scorer"],
    "stage3-scorer": ["stage3/input", "stage3/builder", "stage3/checker", "stage3/clips.json"],
    "stage3-direct": ["stage3/direct"],
    "stage5-scorer": ["stage5/scorer"], "stage5-direct": ["stage5/direct"],
    "stage6-scorer": ["stage6/scorer"], "stage6-direct": ["stage6/direct"],
}
FILE = "closed.json"


class StageClosed(SystemExit):
    """Raised by a stage's run when its output is closed. A SystemExit, so the command line
    prints the message and the pipeline records it, never a crash."""


def read_closed(folder) -> dict:
    path = Path(folder) / FILE
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def is_closed(folder, stage: str) -> bool:
    return stage in read_closed(folder)


def ensure_open(folder, stage: str) -> None:
    """Call at the start of a stage's run, before it writes anything."""
    if is_closed(folder, stage):
        raise StageClosed(f"{stage} is closed for {Path(folder).name}: its saved output is kept. "
                          f"To make it again: python -m app.closed {folder} open {stage}")


def _files(folder: Path, stage: str) -> dict:
    out = {}
    for rel in STAGES[stage]:
        p = folder / rel
        paths = [p] if p.is_file() else sorted(q for q in p.rglob("*") if q.is_file()) if p.is_dir() else []
        for q in paths:
            out[q.relative_to(folder).as_posix()] = q.stat().st_size
    return out


def close(folder, stage: str, note: str | None = None) -> dict:
    """Mark `stage` closed. Refuses a stage that has no saved files yet."""
    folder = Path(folder)
    if stage not in STAGES:
        raise ValueError(f"unknown stage {stage!r}; use one of {', '.join(STAGES)}")
    files = _files(folder, stage)
    if not files:
        raise ValueError(f"{stage} has no saved files in {folder}; run it first")
    data = read_closed(folder)
    data[stage] = {"closed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                   "note": note, "files": files}
    (folder / FILE).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data[stage]


def reopen(folder, stage: str) -> bool:
    folder = Path(folder)
    data = read_closed(folder)
    if stage not in data:
        return False
    del data[stage]
    (folder / FILE).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return True


def changed_files(folder, stage: str) -> list[str]:
    """Files of a closed stage that are now missing or have another size (should be empty)."""
    saved = read_closed(folder).get(stage, {}).get("files", {})
    now = _files(Path(folder), stage) if stage in STAGES else {}
    return sorted(k for k, size in saved.items() if now.get(k) != size)


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 1
    folder, action, stages = argv[0], (argv[1] if len(argv) > 1 else "list"), argv[2:]
    try:
        if action == "close":
            for s in stages:
                info = close(folder, s)
                print(f"closed {s}: {len(info['files'])} files kept")
        elif action == "open":
            for s in stages:
                print(f"opened {s}" if reopen(folder, s) else f"{s} was not closed")
        else:
            data = read_closed(folder)
            for s, info in data.items():
                bad = changed_files(folder, s)
                print(f"{s}: closed {info['closed_at']}, {len(info['files'])} files"
                      + (f", CHANGED since: {', '.join(bad[:5])}" if bad else ""))
            if not data:
                print("no closed stages")
    except ValueError as exc:
        print(exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
