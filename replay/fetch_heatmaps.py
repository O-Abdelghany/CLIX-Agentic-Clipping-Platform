"""Save YouTube "Most replayed" heatmaps for a list of episodes.

For each video ID it first looks for a cached yt-dlp <id>.info.json (the
collection runs already saved one per downloaded episode, so most episodes
need no network request). Only when none is found, or with --refresh, it asks
yt-dlp for the metadata (no download), one video at a time with a pause.

Output: replay/heatmaps/<id>.json per episode, and replay/heatmaps/summary.json.

Facts about the heatmap (YouTube decides these, not us):
- always 100 bins, so one bin = duration / 100 seconds;
- the first bin is often high only because of the intro;
- videos without enough views have no heatmap ("available": false).

Usage:
  python replay/fetch_heatmaps.py --ids data_collection/full/ep_ids_kamel.txt --podcast kamel
  python replay/fetch_heatmaps.py --ids my_ids.txt --cache-dir path/to/cache/episodes
  python replay/fetch_heatmaps.py vH1VyUn-sTk K0ty6m3jK08
"""
import argparse
import datetime
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = Path(__file__).resolve().parent / "heatmaps"
DEFAULT_CACHE_DIRS = [
    ROOT / "data_collection" / "cache" / "full_eps",
    ROOT / "data_collection" / "cache" / "episodes",
]


def read_ids(path):
    ids = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            ids.append(line)
    return ids


def find_cached_info(video_id, cache_dirs):
    for d in cache_dirs:
        d = Path(d)
        if not d.is_dir():
            continue
        hit = d / f"{video_id}.info.json"
        if hit.is_file():
            return hit
        for hit in d.rglob(f"{video_id}.info.json"):
            return hit
    return None


def fetch_info(video_id, timeout=120):
    """Ask yt-dlp for the video's metadata only. Returns a dict or raises."""
    cmd = [sys.executable, "-m", "yt_dlp", "-J", "--skip-download", "--no-warnings",
           "--", video_id]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                         timeout=timeout)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip()[-500:] or f"yt-dlp exit {res.returncode}")
    return json.loads(res.stdout)


def heatmap_record(info, video_id, source):
    """Turn a yt-dlp info dict into our small record. Pure function (tested)."""
    duration = info.get("duration")
    bins = []
    for b in info.get("heatmap") or []:
        try:
            bins.append({"start": float(b["start_time"]), "end": float(b["end_time"]),
                         "value": float(b["value"])})
        except (KeyError, TypeError, ValueError):
            continue
    bins.sort(key=lambda b: b["start"])
    return {
        "video_id": video_id,
        "title": info.get("title"),
        "duration": float(duration) if duration is not None else None,
        "view_count": info.get("view_count"),
        "available": bool(bins),
        "n_bins": len(bins),
        "bin_seconds": round(duration / len(bins), 3) if bins and duration else None,
        "bins": bins,
        "source": source,
        "info_fetched_epoch": info.get("epoch"),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video_ids", nargs="*", help="YouTube video IDs")
    ap.add_argument("--ids", action="append", default=[], help="text file, one ID per line")
    ap.add_argument("--podcast", default=None, help="label stored in the summary")
    ap.add_argument("--cache-dir", action="append", default=[],
                    help="extra folder to search for <id>.info.json (searched recursively)")
    ap.add_argument("--refresh", action="store_true",
                    help="ignore cached info.json and ask YouTube again")
    ap.add_argument("--sleep", type=float, default=8.0,
                    help="seconds to wait between YouTube requests (default 8)")
    ap.add_argument("--out", default=str(OUT_DIR))
    args = ap.parse_args(argv)

    ids = list(args.video_ids)
    for f in args.ids:
        ids += read_ids(f)
    ids = list(dict.fromkeys(ids))  # keep order, drop repeats
    if not ids:
        ap.error("no video IDs given")

    cache_dirs = [Path(d) for d in args.cache_dir] + DEFAULT_CACHE_DIRS
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    summary_path = out / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else {}

    asked_youtube = False
    for i, vid in enumerate(ids, 1):
        cached = None if args.refresh else find_cached_info(vid, cache_dirs)
        try:
            if cached:
                info = json.loads(cached.read_text(encoding="utf-8"))
                source = "cache"
            else:
                if asked_youtube:
                    time.sleep(args.sleep)
                asked_youtube = True
                info = fetch_info(vid)
                source = "yt-dlp"
            rec = heatmap_record(info, vid, source)
            error = None
        except Exception as e:  # one bad video must not stop the run
            rec, error = None, str(e)

        if rec:
            (out / f"{vid}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1),
                                             encoding="utf-8")
        summary[vid] = {
            "podcast": args.podcast or summary.get(vid, {}).get("podcast"),
            "available": rec["available"] if rec else None,
            "duration": rec["duration"] if rec else None,
            "source": rec["source"] if rec else None,
            "error": error,
            "checked_at": datetime.datetime.now().isoformat(timespec="seconds"),
        }
        status = "ERROR " + error[:80] if error else ("heatmap" if rec["available"] else "no heatmap")
        print(f"[{i}/{len(ids)}] {vid}: {status}", flush=True)

    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    done = [summary[v] for v in ids]
    have = sum(1 for s in done if s["available"])
    errs = sum(1 for s in done if s["error"])
    print(f"\n{have}/{len(ids)} have a heatmap, {errs} errors. Saved in {out}")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
