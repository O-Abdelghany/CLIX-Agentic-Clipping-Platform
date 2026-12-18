"""Add engagement numbers to each candidate clip, relative to its own account.

Reads the .info.json yt-dlp saved next to each clip (no new downloads).
Usage: python engagement.py results_kamel.json   -> results_kamel_engagement.json

For each clip:
  views, likes, comments, upload_date, followers (when the platform gives it)
  views_per_day   views / days since upload (older clips had more time)
  like_rate       likes / views
  rel_views       views / median views of the same account's clips in this run
                  (1.0 = normal for that account; 0.1 = a tenth of normal)
Accounts with fewer than 5 clips here get rel_views = null (median too noisy).
"""
import datetime
import json
import os
import statistics
import sys

MIN_ACCOUNT_CLIPS = 5


def info_path(clip_file):
    return os.path.splitext(clip_file.replace("\\", "/"))[0] + ".info.json"


def main(path, today=None):
    today = today or datetime.date.today()
    res = json.load(open(path, encoding="utf-8"))
    rows = []
    for c in res["clips"]:
        f = c.get("file")
        if not f or not os.path.exists(info_path(f)):
            continue
        j = json.load(open(info_path(f), encoding="utf-8"))
        up = j.get("upload_date")
        days = None
        if up:
            d = datetime.date(int(up[:4]), int(up[4:6]), int(up[6:]))
            days = max((today - d).days, 1)
        views, likes = j.get("view_count"), j.get("like_count")
        rows.append({
            "url": c["url"], "platform": c["platform"], "account": c.get("account") or j.get("uploader_id"),
            "status": c["status"], "views": views, "likes": likes, "comments": j.get("comment_count"),
            "upload_date": up, "followers": j.get("channel_follower_count"),
            "views_per_day": round(views / days, 1) if views is not None and days else None,
            "like_rate": round(likes / views, 4) if likes is not None and views else None,
        })
    by_acc = {}
    for r in rows:
        if r["views"] is not None:
            by_acc.setdefault((r["platform"], r["account"]), []).append(r["views"])
    for r in rows:
        vs = by_acc.get((r["platform"], r["account"]), [])
        med = statistics.median(vs) if len(vs) >= MIN_ACCOUNT_CLIPS else None
        r["rel_views"] = round(r["views"] / med, 3) if med and r["views"] is not None else None
    out = os.path.splitext(path)[0] + "_engagement.json"
    json.dump(rows, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    kept = [r for r in rows if r["status"] == "clip"]
    low = [r for r in kept if r["likes"] is not None and r["likes"] < 10]
    rel_low = [r for r in kept if r["rel_views"] is not None and r["rel_views"] < 0.2]
    print(f"{out}: {len(rows)} clips with info; kept {len(kept)}; kept with <10 likes {len(low)}; "
          f"kept with <0.2x their account's median views {len(rel_low)}")


if __name__ == "__main__":
    main(sys.argv[1])
