"""Save and load the Stage 2 episode map: a small index plus pointer files.

data/episodes/<id>/stage2/
    index.json      small: segment IDs, times, titles, threads, kinds, ad flags, moment IDs, files
    skeleton.json   segments with summaries, episode summary
    entities.json   people and things
    links.json      all links
    errors.json     stage errors (empty list when all went well)
    segments/SEG01.json ...  questions, moments, references for one segment
Files are UTF-8 with Arabic kept as is (ensure_ascii=False).
"""

import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import TypeAdapter

from app.schemas.stage2 import (Entity, IndexEntry, Link, SegmentDetail, Skeleton, StageError)


def _write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def _dump(items) -> list:
    return [i.model_dump(mode="json") for i in items]


def write_stage2(episode_dir, skeleton: Skeleton, entities: list[Entity], links: list[Link],
                 details: list[SegmentDetail], errors: list[StageError],
                 pass3_model: str | None = None) -> Path:
    out = Path(episode_dir) / "stage2"
    detail_by_id = {d.segment_id: d for d in details}
    index = []
    for s in skeleton.segments:
        d = detail_by_id.get(s.id)
        file = f"segments/{s.id}.json"
        if d is not None:
            _write(out / file, d.model_dump(mode="json"))
        index.append(IndexEntry(id=s.id, start=s.start, end=s.end, title=s.title, thread=s.thread,
                                kind=s.kind, ad=bool(d and d.ad) or s.kind == "ad",
                                moments=[m.id for m in d.moments] if d else [], file=file))
    used = {s.model for s in skeleton.segments} | {d.model for d in details} | {pass3_model}
    used |= {m.model for d in details for m in d.moments}
    _write(out / "index.json", {"episode_id": skeleton.episode_id, "segments": _dump(index),
                                "models_used": sorted(u for u in used if u),
                                "pass3_model": pass3_model, "error_count": len(errors)})
    _write(out / "skeleton.json", skeleton.model_dump(mode="json"))
    _write(out / "entities.json", _dump(entities))
    _write(out / "links.json", _dump(links))
    _write(out / "errors.json", _dump(errors))
    return out


@dataclass
class EpisodeMap:
    folder: Path
    index: list[IndexEntry]
    skeleton: Skeleton
    entities: list[Entity]
    links: list[Link]

    def segment(self, segment_id: str) -> SegmentDetail:
        entry = next(e for e in self.index if e.id == segment_id)
        return SegmentDetail.model_validate_json((self.folder / entry.file).read_text(encoding="utf-8"))


def load_episode_map(episode_dir) -> EpisodeMap:
    folder = Path(episode_dir) / "stage2"

    def read(name):
        return json.loads((folder / name).read_text(encoding="utf-8"))
    return EpisodeMap(
        folder=folder,
        index=TypeAdapter(list[IndexEntry]).validate_python(read("index.json")["segments"]),
        skeleton=Skeleton.model_validate(read("skeleton.json")),
        entities=TypeAdapter(list[Entity]).validate_python(read("entities.json")),
        links=TypeAdapter(list[Link]).validate_python(read("links.json")))
