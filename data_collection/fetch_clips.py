"""Download the audio of candidate clips (small, audio only) and note caption availability.

Usage: python fetch_clips.py clips.json out_dir
clips.json: list of {"url", "platform", "source"} (extra keys are kept).
Writes out_dir/<platform>_<id>.<ext> and out_dir/clips_meta.json.
"""
import glob
import json
import re
from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
import sys
import time


WORKERS = 3   # parallel downloads; keep small to be polite


def fetch(clip, out_dir):
    t0 = time.time()
    key = re.split(r"[/=]", clip["url"].rstrip("/"))[-1]          # id taken from the URL
    tmpl = os.path.join(out_dir, f"{clip['platform']}_{key}.%(ext)s")
    r = subprocess.run(
        [sys.executable, "-m", "yt_dlp", "-f", "wa[format_note*=original]/wa[format_note*=Default]/wa[language=ar]/wa/worst", "--no-overwrites",
         "--write-info-json", "--sleep-requests", "1", "-o", tmpl, clip["url"]],
        capture_output=True, text=True, encoding="utf-8", errors="replace")
    infos = glob.glob(glob.escape(os.path.join(out_dir, f"{clip['platform']}_{key}")) + ".info.json")
    clip["download_s"] = round(time.time() - t0, 1)
    if r.returncode != 0 or not infos:
        clip["error"] = (r.stderr.strip().splitlines() or ["unknown"])[-1][:200]
        return clip
    info = json.load(open(infos[-1], encoding="utf-8"))
    base = infos[-1][:-len(".info.json")]
    media = [f for f in glob.glob(base + ".*") if not f.endswith((".json", ".part"))]
    clip.update({
        "id": info.get("id"), "file": media[0] if media else None,
        "title": info.get("title") or info.get("description", "")[:120],
        "duration": info.get("duration"), "channel": info.get("channel") or info.get("uploader"),
        "uploader_id": info.get("uploader_id") or info.get("channel_id"),
        "views": info.get("view_count"), "description": (info.get("description") or "")[:500],
        "captions_ar": sorted(k for k in (info.get("subtitles") or {}) if k.startswith("ar")),
        "auto_captions_ar": sorted(k for k in (info.get("automatic_captions") or {})
                                   if k.startswith("ar") and "-" not in k),
    })
    return clip


def main(list_path, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    meta_path = os.path.join(out_dir, "clips_meta.json")
    done = {c["url"]: c for c in json.load(open(meta_path, encoding="utf-8"))} \
        if os.path.exists(meta_path) else {}
    todo = [c for c in json.load(open(list_path, encoding="utf-8"))
            if not (c["url"] in done and "error" not in done[c["url"]])]
    with ThreadPoolExecutor(WORKERS) as pool:
        for i, clip in enumerate(pool.map(lambda c: fetch(c, out_dir), todo)):
            done[clip["url"]] = clip
            print(clip.get("error", "ok"), clip["url"], flush=True)
            if i % 20 == 0 or i == len(todo) - 1:
                json.dump(list(done.values()), open(meta_path, "w", encoding="utf-8"),
                          ensure_ascii=False, indent=1)

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
