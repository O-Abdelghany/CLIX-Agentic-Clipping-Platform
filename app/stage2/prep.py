"""Stage 2 preparation, step 1: load the Stage 1 files and check them.

Usage:
    python -m app.stage2.prep data/episodes/<episode_id>

Prints the check report. Exit code 1 when there are errors.
"""

import json
import sys
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ValidationError

from app.schemas.stage1 import Episode, Event, Sentence, Turn, VoiceFile
from app.stage2.checks import run_checks
from app.stage2.report import CheckReport

# Marks a file that could not be read (JSON null is a real value, so None cannot be used).
_MISSING = object()

FILES = ("episode.json", "transcript.json", "speakers.json", "voice.json", "events.json")


@dataclass
class Stage1Data:
    episode: Episode
    sentences: list[Sentence]
    turns: list[Turn]
    voice: VoiceFile
    events: list[Event]


def _stage1_folder(folder: Path) -> Path:
    return folder / "stage1" if (folder / "stage1").is_dir() else folder


def _read_json(path: Path, report: CheckReport):
    """Check 1: the file exists and is valid JSON. Returns _MISSING on failure."""
    if not path.is_file():
        report.add(1, "error", "file is missing", path.name)
        return _MISSING
    try:
        # utf-8-sig also accepts files saved with a byte-order mark.
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        report.add(1, "error", f"not valid UTF-8 JSON: {exc}", path.name)
        return _MISSING


def _short(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(str(x) for x in e['loc']) or 'record'}: {e['msg']}" for e in exc.errors()
    )


def _parse_one(model: type[BaseModel], raw, name: str, report: CheckReport):
    """Check 2 for one object. Returns the model or None."""
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        report.add(2, "error", _short(exc), name)
        return None


def _parse_list(model: type[BaseModel], raw, name: str, id_field: str, report: CheckReport):
    """Check 2 for a file holding a list of records. Returns the list or None."""
    if not isinstance(raw, list):
        report.add(2, "error", "expected a JSON list of records", name)
        return None
    items, failed = [], False
    for i, record in enumerate(raw):
        item_id = record.get(id_field) if isinstance(record, dict) else None
        try:
            items.append(model.model_validate(record))
        except ValidationError as exc:
            report.add(2, "error", _short(exc), item_id or f"{name}[{i}]")
            failed = True
    return None if failed else items


def load_stage1(folder: str | Path) -> tuple[Stage1Data | None, CheckReport]:
    """Load a Stage 1 delivery and run the code checks.

    `folder` is the episode folder or its stage1/ subfolder. Never raises on bad
    input: problems go into the report. Data is None when a file is missing, is not
    valid JSON, or a record lacks a field or has the wrong type. Wrong values
    (bad times, unknown language, ...) are reported with the data still returned;
    use `report.ok` to decide whether Stage 2 may continue.
    """
    report = CheckReport()
    base = _stage1_folder(Path(folder))
    raw = {name: _read_json(base / name, report) for name in FILES}

    # Parse every file that did load, so all check 1-2 problems show at once.
    parsed = {
        "episode": raw["episode.json"] is not _MISSING
        and _parse_one(Episode, raw["episode.json"], "episode.json", report),
        "sentences": raw["transcript.json"] is not _MISSING
        and _parse_list(Sentence, raw["transcript.json"], "transcript.json", "sentence_id", report),
        "turns": raw["speakers.json"] is not _MISSING
        and _parse_list(Turn, raw["speakers.json"], "speakers.json", "turn_id", report),
        "voice": raw["voice.json"] is not _MISSING
        and _parse_one(VoiceFile, raw["voice.json"], "voice.json", report),
        "events": raw["events.json"] is not _MISSING
        and _parse_list(Event, raw["events.json"], "events.json", "event_id", report),
    }
    if not report.ok:
        return None, report

    data = Stage1Data(**parsed)
    run_checks(data, report)
    return data, report


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: python -m app.stage2.prep <episode folder>")
        return 2
    _, report = load_stage1(argv[0])
    # Messages may quote Arabic words; a Windows console may not default to UTF-8.
    sys.stdout.reconfigure(encoding="utf-8")
    print(report.summary())
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
