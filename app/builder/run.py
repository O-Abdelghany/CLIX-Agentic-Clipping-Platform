"""Run the Stage 3 builder on one episode.

    python -m app.builder.run data/episodes/<episode_id> --scores runs/scorer/trained_scores.csv
        [--top 10] [--no-cold-open] [--episode-id ID]

Reads Stage 1 (stage1/ of the episode folder) and the scorer's window scores (a CSV with
ep,start,end,score, as scorer_compare writes), takes the top non-overlapping windows of this
episode, builds one clip from each, and writes <episode>/stage3/builder/: input.json (the windows used), model_calls.json (every
prompt and answer) and clips.json (the clips, before the checker).
"""

import argparse
import csv
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from app.builder.build import (BoundsPicker, Candidate, ColdOpenPicker, LLMBoundsPicker,
                               LLMColdOpenPicker, build_clip, make_request, top_windows)
from app.config import BUILDER_TOP_WINDOWS
from app.llm import LLMRateLimitError, call_model
from app.records import RecordingAsk, write_json
from app.schemas.stage1 import Event, Sentence


def read_scores(path: str | Path, episode_id: str, scorer: str | None = None) -> list[Candidate]:
    """Window scores of one episode from a scorer CSV (columns ep,start,end,score)."""
    out = []
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row["ep"] == episode_id:
                out.append(Candidate(episode_id=episode_id, start=float(row["start"]),
                                     end=float(row["end"]), score=float(row["score"]),
                                     scorer=scorer))
    return out


@dataclass
class EpisodeInput:
    """The parts of Stage 1 the builder reads."""
    episode_id: str
    sentences: list[Sentence]
    events: list[Event]
    skipped: list[str]  # records that could not be used, and why


def load_episode(folder: str | Path) -> EpisodeInput:
    """Read transcript.json and events.json leniently.

    Real Stage 1 output has a few sentences with no times (they cannot be cut, so they are
    skipped) or no language (the builder never uses it, so "unknown" is stored). Any other
    broken record is skipped and listed, never a crash. The strict checks stay in app.stage2.prep.
    """
    folder = Path(folder)
    s1 = folder / "stage1" if (folder / "stage1").is_dir() else folder

    def read(name, default):
        path = s1 / name
        return json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else default

    episode = read("episode.json", {})
    sentences, events, skipped = [], [], []
    for raw in read("transcript.json", []):
        name = raw.get("sentence_id", "?")
        if raw.get("start") is None or raw.get("end") is None:
            skipped.append(f"{name}: no start/end time")
            continue
        try:
            sentences.append(Sentence.model_validate({**raw, "language": raw.get("language") or "unknown"}))
        except ValidationError as exc:
            skipped.append(f"{name}: {exc.errors()[0]['msg']}")
    for raw in read("events.json", []):
        try:
            events.append(Event.model_validate(raw))
        except ValidationError as exc:
            skipped.append(f"{raw.get('event_id', '?')}: {exc.errors()[0]['msg']}")
    sentences.sort(key=lambda s: s.start)
    return EpisodeInput(episode_id=episode.get("episode_id") or folder.name, sentences=sentences,
                        events=events, skipped=skipped)


def build_episode(data, candidates: list[Candidate], picker: BoundsPicker,
                  cold_picker: ColdOpenPicker | None) -> dict:
    """Build one clip per candidate. Never raises on a model problem: errors are recorded."""
    clips, errors = [], []
    for n, cand in enumerate(candidates, 1):
        request = make_request(data.sentences, data.events, cand)
        try:
            clip, why = build_clip(request, picker, cold_picker, clip_id=f"CLIP{n:02d}")
        except LLMRateLimitError as exc:
            errors.append({"window": [cand.start, cand.end],
                           "error": f"stopped: model rate limit ({exc})"})
            break
        if clip is not None:
            clips.append(clip.model_dump())
        else:
            errors.append({"window": [cand.start, cand.end], "error": why})
    return {"clips": clips, "errors": errors}


def run_builder(folder: str | Path, scores_csv: str | Path, top: int = BUILDER_TOP_WINDOWS,
                cold_open: bool = True, episode_id: str | None = None,
                picker: BoundsPicker | None = None, cold_picker: ColdOpenPicker | None = None,
                scorer: str | None = None) -> dict:
    folder = Path(folder)
    data = load_episode(folder)
    if not data.sentences:
        raise SystemExit(f"no usable Stage 1 sentences in {folder}")
    ep = episode_id or data.episode_id
    if scorer is None:
        stem = Path(scores_csv).stem
        scorer = stem[:-len("_scores")] if stem.endswith("_scores") else stem
    candidates = top_windows(read_scores(scores_csv, ep, scorer), top)
    if not candidates:
        raise SystemExit(f"no scorer windows for episode {ep!r} in {scores_csv}")
    write_json(folder / "stage3" / "builder" / "input.json", {
        "episode_id": ep, "scores_file": str(scores_csv), "top": top,
        "windows": [vars(c) for c in candidates], "skipped_stage1": data.skipped})
    recorder = RecordingAsk(call_model, "builder")
    picker = picker or LLMBoundsPicker(recorder)
    if cold_open and cold_picker is None:
        cold_picker = LLMColdOpenPicker(recorder)
    result = {"episode_id": ep, "scores_file": str(scores_csv), "skipped_stage1": data.skipped,
              **build_episode(data, candidates, picker, cold_picker if cold_open else None)}
    write_json(folder / "stage3" / "builder" / "model_calls.json", recorder.calls)
    out = write_json(folder / "stage3" / "builder" / "clips.json", result)
    result["path"] = str(out)
    return result


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Stage 3 builder: top scorer windows -> clips")
    parser.add_argument("episode")
    parser.add_argument("--scores", required=True, help="scorer CSV (ep,start,end,score)")
    parser.add_argument("--top", type=int, default=BUILDER_TOP_WINDOWS)
    parser.add_argument("--no-cold-open", action="store_true")
    parser.add_argument("--episode-id", default=None, help="episode id in the CSV, if different")
    args = parser.parse_args(argv)
    result = run_builder(args.episode, args.scores, args.top, not args.no_cold_open,
                         args.episode_id)
    passed = sum(1 for c in result["clips"] if c["status"] == "pass")
    print(f"{len(result['clips'])} clips ({passed} pass the code checks), "
          f"{len(result['errors'])} windows without a clip -> {result['path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
