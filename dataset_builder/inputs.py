"""Read clip-matching outputs into one simple shape.

Two input kinds are supported:
1. A single collection run:  results_<podcast>.json  ({"clips": [...], "moments": [...]})
   plus the episode list (for durations) and, optionally, results_<podcast>_engagement.json.
2. The merged teammate dataset from teammate_kit/merge.py:  merged/moments.json
   ({"episodes": [...], "moments": [...]}) plus, optionally, merged/all_clips.json.

Everything comes out as:
  episodes: {(podcast, ep_id): {"podcast", "ep", "duration", "title"}}
  moments:  list of {"moment_id", "podcast", "ep", "start", "end",
                     "n_uploaders", "platforms", "uploads", "rel_views"}
rel_views = the BEST views-vs-own-account-median among the moment's uploads (None if unknown).
"""
import json
import os
import statistics


def _read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def rel_views_from_clips(clips, min_account_clips):
    """views / median views of the same (platform, account) in this list; None if < min clips."""
    by_acc = {}
    for c in clips:
        if c.get("views") is not None:
            by_acc.setdefault((c.get("platform"), c.get("account")), []).append(c["views"])
    out = {}
    for c in clips:
        vs = by_acc.get((c.get("platform"), c.get("account")), [])
        med = statistics.median(vs) if len(vs) >= min_account_clips else None
        out[c["url"]] = round(c["views"] / med, 3) if med and c.get("views") is not None else None
    return out


def _best(values):
    vals = [v for v in values if v is not None]
    return max(vals) if vals else None


def _episode_rows(raw):
    """Accept a list of episodes, or a {podcast: [episodes]} dict like data_collection/full/episodes.json."""
    if isinstance(raw, dict) and "episodes" in raw:
        raw = raw["episodes"]
    if isinstance(raw, dict):
        return [dict(e, podcast=e.get("podcast", k)) for k, rows in raw.items() for e in rows]
    return list(raw)


def _duration(e):
    for k in ("duration", "dur"):
        if e.get(k) is not None:
            return float(e[k])
    return None


def _moment(podcast, m, rel):
    start, end = float(m["ep_start"]), float(m["ep_end"])
    uploads = list(m.get("uploads", []))
    return {
        "moment_id": m.get("moment_id") or f"{podcast}_{m['ep']}_{int(start)}",
        "podcast": podcast, "ep": m["ep"], "start": start, "end": end,
        "n_uploaders": m.get("n_uploaders") or len(set(m.get("uploaders", []))) or 1,
        "platforms": sorted(m.get("platforms", [])),
        "uploads": uploads,
        "rel_views": _best(rel.get(u) for u in uploads),
    }


def load_results(results_path, podcast, episodes_path, engagement_path=None, min_account_clips=5):
    """One collection run (input kind 1)."""
    res = _read(results_path)
    if engagement_path:
        rel = {r["url"]: r.get("rel_views") for r in _read(engagement_path)}
    else:
        rel = rel_views_from_clips(res.get("clips", []), min_account_clips)
    eps = {}
    for e in _episode_rows(_read(episodes_path)):
        if e.get("podcast", podcast) != podcast:
            continue
        eps[(podcast, e["id"])] = {"podcast": podcast, "ep": e["id"], "duration": _duration(e),
                                   "title": e.get("title", "")}
    moments = [_moment(podcast, m, rel) for m in res["moments"]]
    return eps, moments


def load_merged(moments_path, clips_path=None, min_account_clips=5):
    """Merged teammate dataset (input kind 2)."""
    d = _read(moments_path)
    rel = rel_views_from_clips(_read(clips_path), min_account_clips) if clips_path else {}
    eps = {}
    for e in d.get("episodes", []):
        eps[(e["podcast"], e["id"])] = {"podcast": e["podcast"], "ep": e["id"],
                                        "duration": _duration(e), "title": e.get("title", "")}
    moments = [_moment(m["podcast"], m, rel) for m in d["moments"]]
    return eps, moments


def load_replay(path):
    """Optional YouTube "most replayed" data. `path` is either
    - a folder of heatmaps (replay/heatmaps/<video_id>.json: {"available", "bins": [{start, end, value 0-1}]}), or
    - one JSON file {ep: [[start, end, value], ...]}  (value optional, default 1.0).
    Returns {ep: [(start, end, value), ...]}; episodes without data are left out."""
    if not path:
        return {}
    out = {}
    if os.path.isdir(path):
        for name in sorted(os.listdir(path)):
            if not name.endswith(".json") or name == "summary.json":
                continue
            d = _read(os.path.join(path, name))
            if d.get("available") and d.get("bins"):
                out[d.get("video_id") or name[:-5]] = [
                    (float(b["start"]), float(b["end"]), float(b["value"])) for b in d["bins"]]
        return out
    for ep, spans in _read(path).items():
        out[ep] = [(float(s[0]), float(s[1]), float(s[2]) if len(s) > 2 else 1.0) for s in spans]
    return out
