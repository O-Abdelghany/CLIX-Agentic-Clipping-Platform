"""Collect what every stage saved for one episode, for the debug page. Read only: it never
writes, never calls a model, and a missing or broken file is shown as missing, never a crash.

Where each stage saves its files (see each stage's run.py):
  stage0/source.json, stage1/*.json                  video source and Stage 1 delivery
  stage3/scorer/<option>_scores.csv                  scorer options (architecture 1 input)
  stage3/input|builder|checker/..., stage3/clips.json            Stage 3 architecture 1
  stage3/direct/input|finder|checker/..., direct/clips.json      Stage 3 architecture 2
  stage5/<arch>/index.json + CLIP01.json ...         edit plans
  stage6/<arch>/index.json + CLIP01.mp4 ...          rendered videos
  stage7/<arch>/decisions.json                       review decisions
"""

import csv
import json
from pathlib import Path

ARCHS = {
    "scorer": {"label": "Architecture 1: scorer -> builder -> checker", "dir": Path("stage3"),
               "input": "input/windows.json", "calls": ["builder/model_calls.json",
                                                        "checker/model_calls.json"],
               "report_key": "windows"},
    "direct": {"label": "Architecture 2: LLM reads chunks -> checker", "dir": Path("stage3/direct"),
               "input": "input/chunks.json", "calls": ["finder/model_calls.json",
                                                       "checker/model_calls.json"],
               "report_key": "clips"},
}
REPLAY_DIR = Path(__file__).resolve().parents[2] / "replay" / "heatmaps"
TOP_N = 10


def read_json(path: Path, default=None):
    """The file's JSON, or `default` when it is missing or broken."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def overlap(a, b) -> float:
    """Overlap of two (start, end) spans as a share of the shorter one (0..1)."""
    inter = min(a[1], b[1]) - max(a[0], b[0])
    shorter = min(a[1] - a[0], b[1] - b[0])
    return max(0.0, inter) / shorter if shorter > 0 else 0.0


# ---------------- Stage 1 ----------------

def load_sentences(folder: Path) -> list[dict]:
    """Stage 1 sentences in time order (only id, speaker, times, text); [] when missing."""
    rows = read_json(folder / "stage1" / "transcript.json", []) or []
    out = [{"id": r.get("sentence_id", "?"), "speaker": r.get("speaker_id"),
            "start": r.get("start"), "end": r.get("end"), "text": r.get("text") or ""}
           for r in rows if isinstance(r, dict)]
    return sorted(out, key=lambda r: r["start"] if r["start"] is not None else -1)


def stage1_summary(folder: Path, sentences: list[dict]) -> dict:
    s1 = folder / "stage1"
    episode = read_json(s1 / "episode.json", {}) or {}
    events = read_json(s1 / "events.json", []) or []
    speakers = read_json(s1 / "speakers.json", []) or []
    kinds = {}
    for e in events:
        if isinstance(e, dict):
            kinds[e.get("type", "?")] = kinds.get(e.get("type", "?"), 0) + 1
    checks = read_json(s1 / "checks.json", {}) or {}
    times = [s["end"] for s in sentences if s["end"] is not None]
    return {"present": s1.is_dir(), "episode_id": episode.get("episode_id") or folder.name,
            "duration": episode.get("duration") or (max(times) if times else 0.0),
            "tools": episode.get("tools") or {}, "sentences": len(sentences),
            "untimed": sum(1 for s in sentences if s["start"] is None or s["end"] is None),
            "speakers": len({t.get("speaker_id") for t in speakers if isinstance(t, dict)}),
            "turns": len(speakers),
            "events": kinds, "checks": checks.get("summary"),
            "failed_checks": [c for c in checks.get("checks", []) if c.get("status") == "fail"],
            "source": read_json(folder / "stage0" / "source.json")}


def text_of(sentences: list[dict], start_id: str | None, end_id: str | None) -> list[dict]:
    """The sentences from start_id to end_id (inclusive); [] when an id is unknown."""
    ids = [s["id"] for s in sentences]
    if start_id not in ids or end_id not in ids:
        return []
    a, b = ids.index(start_id), ids.index(end_id)
    return sentences[a:b + 1]


def text_between(sentences: list[dict], start: float, end: float) -> str:
    """The text of the sentences that overlap [start, end]."""
    return " ".join(s["text"] for s in sentences if s["start"] is not None and s["end"] is not None
                    and s["end"] > start and s["start"] < end)


# ---------------- scorer options ----------------

def read_scores(path: Path, episode_id: str) -> list[dict]:
    """Windows of this episode from a scorer CSV (ep,start,end,score), best first."""
    rows = []
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                try:
                    rows.append({"ep": r.get("ep"), "start": float(r["start"]),
                                 "end": float(r["end"]), "score": float(r["score"])})
                except (KeyError, TypeError, ValueError):
                    continue
    except OSError:
        return []
    mine = [r for r in rows if r["ep"] == episode_id]
    return sorted(mine or rows, key=lambda r: -r["score"])


def scorer_options(folder: Path, episode_id: str, sentences: list[dict]) -> list[dict]:
    """One entry per scorer option found: its windows and its top windows with their text."""
    paths = sorted((folder / "stage3" / "scorer").glob("*_scores.csv"))
    used = (read_json(folder / "stage3" / "input" / "windows.json", {}) or {}).get("scores_file")
    if used and Path(used).is_file() and all(Path(used).resolve() != p.resolve() for p in paths):
        paths.append(Path(used))
    options = []
    for p in paths:
        windows = read_scores(p, episode_id)
        top = [dict(w, rank=i + 1, text=text_between(sentences, w["start"], w["end"]))
               for i, w in enumerate(windows[:TOP_N])]
        try:
            shown = p.resolve().relative_to(folder.resolve()).as_posix()
        except ValueError:
            shown = str(p)  # a scores file outside the episode folder
        options.append({"name": p.stem.removesuffix("_scores"), "file": shown,
                        "windows": windows, "top": top})
    return options


def agreement(options: list[dict]) -> list[dict]:
    """For each pair of options: how many of A's top windows overlap (>50%) one of B's."""
    rows = []
    for i, a in enumerate(options):
        for b in options[i + 1:]:
            shared = sum(1 for wa in a["top"] if any(
                overlap((wa["start"], wa["end"]), (wb["start"], wb["end"])) > 0.5 for wb in b["top"]))
            rows.append({"a": a["name"], "b": b["name"], "shared": shared,
                         "of": min(len(a["top"]), len(b["top"]))})
    return rows


# ---------------- Stage 3 (both architectures) ----------------

def stage3_arch(folder: Path, arch: str, sentences: list[dict]) -> dict:
    spec = ARCHS[arch]
    base = folder / spec["dir"]
    clips_doc = read_json(base / "clips.json", None)
    report = read_json(base / "checker" / "report.json", {}) or {}
    items = []
    for n, r in enumerate(report.get(spec["report_key"], []) or [], 1):
        rounds = []
        for rd in r.get("rounds", []):
            clip = rd.get("clip", {})
            rounds.append({**rd, "lines": _clip_lines(clip, sentences)})
        items.append({**r, "n": n, "rounds": rounds})
    accepted = (clips_doc or {}).get("clips", [])
    counts = {}
    for it in items:
        counts[it.get("outcome", "?")] = counts.get(it.get("outcome", "?"), 0) + 1
    calls = []
    for rel in spec["calls"]:
        path = base / rel
        data = read_json(path, None)
        if data is not None:
            calls.append({"file": path.relative_to(folder).as_posix(), "count": len(data),
                          "errors": sum(1 for c in data if c.get("error"))})
    extra = {}
    if arch == "direct":
        extra["found"] = (read_json(base / "finder" / "clips.json", {}) or {})
    return {"arch": arch, "label": spec["label"], "present": clips_doc is not None or bool(items),
            "input": read_json(base / spec["input"], None),
            "input_file": (spec["dir"] / spec["input"]).as_posix(),
            "items": items, "accepted": accepted, "counts": counts,
            "stopped": report.get("stopped"), "calls": calls, **extra}


def _clip_lines(clip: dict, sentences: list[dict]) -> list[dict]:
    """What the viewer hears, in play order: the cold open line (marked), then the main part."""
    lines = []
    cold = clip.get("cold_open")
    if cold:
        lines += [dict(s, cold=True) for s in text_of(sentences, cold.get("sentence_id"),
                                                     cold.get("sentence_id"))]
    return lines + text_of(sentences, clip.get("start_id"), clip.get("end_id"))


def compare_archs(a: list[dict], b: list[dict]) -> list[dict]:
    """Accepted clips of both architectures matched by time overlap (>50% of the shorter)."""
    rows, used = [], set()
    for ca in a:
        match = None
        for j, cb in enumerate(b):
            if j not in used and overlap((ca["start"], ca["end"]), (cb["start"], cb["end"])) > 0.5:
                match = j
                break
        if match is not None:
            used.add(match)
        rows.append({"scorer": ca, "direct": b[match] if match is not None else None})
    rows += [{"scorer": None, "direct": cb} for j, cb in enumerate(b) if j not in used]
    return sorted(rows, key=lambda r: (r["scorer"] or r["direct"])["start"])


# ---------------- Stages 5, 6, 7 ----------------

def later_stages(folder: Path, arch: str) -> dict:
    s5 = folder / "stage5" / arch
    s6 = folder / "stage6" / arch
    plans = {}
    index5 = read_json(s5 / "index.json", None)
    for row in (index5 or {}).get("clips", []):
        plans[row["clip_id"]] = read_json(s5 / row.get("file", f"{row['clip_id']}.json"), {})
    index6 = read_json(s6 / "index.json", None)
    renders = {r["clip_id"]: dict(r, video=(f"stage6/{arch}/{r['file']}" if r.get("file") else None))
               for r in (index6 or {}).get("clips", [])}
    return {"edit": index5, "plans": plans, "render": index6, "renders": renders,
            "decisions": read_json(folder / "stage7" / arch / "decisions.json", None)}


# ---------------- all of it ----------------

def replay_heatmap(episode_id: str, replay_dir: Path = REPLAY_DIR):
    data = read_json(Path(replay_dir) / f"{episode_id}.json", None)
    return data if data and data.get("available") and data.get("bins") else None


def list_files(folder: Path) -> list[dict]:
    out = []
    for p in sorted(folder.rglob("*")):
        if p.is_file():
            out.append({"path": p.relative_to(folder).as_posix(), "bytes": p.stat().st_size})
    return out


def collect(folder, replay_dir: Path = REPLAY_DIR) -> dict:
    folder = Path(folder)
    sentences = load_sentences(folder)
    s1 = stage1_summary(folder, sentences)
    ep = s1["episode_id"]
    options = scorer_options(folder, ep, sentences)
    archs = {a: stage3_arch(folder, a, sentences) for a in ARCHS}
    return {"folder": str(folder), "episode_id": ep, "stage1": s1, "sentences": sentences,
            "options": options, "agreement": agreement(options), "archs": archs,
            "pairs": compare_archs(archs["scorer"]["accepted"], archs["direct"]["accepted"]),
            "later": {a: later_stages(folder, a) for a in ARCHS},
            "replay": replay_heatmap(ep, replay_dir), "files": list_files(folder),
            "closed": read_json(folder / "closed.json", {}) or {}}
