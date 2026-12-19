"""Find candidate clips of an episode on YouTube by searching "guest + podcast name".

Usage: python search_clips.py queries.txt out.json
queries.txt: one line per episode: <episode_id>|<query 1>|<query 2>|...
Keeps videos of 20 s to 10 min that are not the episode itself.
"""
import json
import subprocess
import sys

MAX_RESULTS = 25


def search(query):
    out = subprocess.run(
        [sys.executable, "-m", "yt_dlp", "--flat-playlist", "-J",
         f"ytsearch{MAX_RESULTS}:{query}"],
        capture_output=True, text=True, encoding="utf-8")
    if out.returncode != 0:
        print("search failed:", query, out.stderr[-300:])
        return []
    return json.loads(out.stdout).get("entries", [])


def main(queries_path, out_path):
    found = {}
    for line in open(queries_path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        ep_id, *queries = line.split("|")
        for q in queries:
            for e in search(q):
                dur = e.get("duration") or 0
                if e["id"] == ep_id or not (20 <= dur <= 600):
                    continue
                rec = found.setdefault(e["id"], {
                    "id": e["id"], "platform": "youtube",
                    "url": f"https://www.youtube.com/watch?v={e['id']}",
                    "title": e.get("title"), "duration": dur,
                    "channel": e.get("channel") or e.get("uploader"),
                    "channel_id": e.get("channel_id"),
                    "views": e.get("view_count"),
                    "found_by": [], "hint_episode": ep_id})
                rec["found_by"].append(q)
    json.dump(list(found.values()), open(out_path, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(len(found), "candidate clips ->", out_path)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
