"""Match every downloaded clip against the episodes, apply the agreed filters, and dedupe.

Usage: python run_test.py cache/episodes cache/clips results.json
Filters (agreed with ammar):
- keep each continuous matched piece of 30 s - 3 min as a clip (splits compilations)
- teaser: only short scattered pieces (< 30 s each) -> dropped
- full re-upload: matched audio covers > 3 min -> dropped
- cold open: a piece from later in the episode plays before the main piece -> noted
- the same moment (same episode, ranges overlap > 50%) across uploads -> one moment,
  with the number of distinct uploaders as a booster
"""
import json
import os
import sys
import time

import match

MIN_PIECE, MAX_PIECE = 30.0, 180.0
MIN_PIECE_FOR_COUNT = 3.0   # ignore matched bits shorter than this (noise)
JUMP_CUT_GAP = 15.0         # next piece starts <= 15 s later in the episode -> same moment, edited
INTRO_S = 150.0             # pieces from the episode's first 2.5 min copy its opening trailer


def merge_jump_cuts(pieces):
    """Clippers cut pauses and words out of one moment; join those pieces back together."""
    out = []
    for p in sorted(pieces, key=lambda p: p["clip_start"]):
        q = out[-1] if out else None
        if q and q["ep"] == p["ep"] and -2 <= p["ep_start"] - q["ep_end"] <= JUMP_CUT_GAP \
                and p["clip_start"] - q["clip_end"] <= 5:
            q["clip_end"] = max(q["clip_end"], p["clip_end"])
            q["ep_end"] = max(q["ep_end"], p["ep_end"])
            q["jump_cuts"] = q.get("jump_cuts", 0) + 1
        else:
            out.append(dict(p))
    return out


def classify(r):
    pieces = [p for p in r["pieces"] if p["clip_end"] - p["clip_start"] >= MIN_PIECE_FOR_COUNT]
    if not pieces:
        return "no_match", [], None
    pieces = merge_jump_cuts(pieces)
    if all(p["ep_start"] < INTRO_S for p in pieces):
        return "episode_trailer", [], None
    total = sum(p["clip_end"] - p["clip_start"] for p in pieces)
    if total > MAX_PIECE + 30:
        return "full_reupload", [], None
    keep = [p for p in pieces if MIN_PIECE <= p["clip_end"] - p["clip_start"] <= MAX_PIECE
            and p["ep_start"] >= INTRO_S]
    cold_open = None
    if keep:
        main = max(keep, key=lambda p: p["clip_end"] - p["clip_start"])
        before = [p for p in pieces if p["clip_end"] <= main["clip_start"] + 1
                  and p["ep"] == main["ep"] and p["ep_start"] > main["ep_start"]]
        if before:
            cold_open = {"clip_start": before[0]["clip_start"], "clip_end": before[0]["clip_end"],
                         "ep_start": before[0]["ep_start"], "ep_end": before[0]["ep_end"]}
        return ("compilation" if len(keep) > 1 else "clip"), keep, cold_open
    if len(pieces) >= 2:
        return "teaser", [], None
    return "too_short", [], None


def overlap(a, b):
    inter = min(a["ep_end"], b["ep_end"]) - max(a["ep_start"], b["ep_start"])
    return inter / min(a["ep_end"] - a["ep_start"], b["ep_end"] - b["ep_start"])


def main(ep_dir, clip_dir, out_path):
    eps = match.Episodes(ep_dir)
    meta = [c for d in clip_dir.split(",")          # several clip folders, comma-separated
            for c in json.load(open(f"{d}/clips_meta.json", encoding="utf-8"))]
    # checkpoint: one JSON line per matched clip, so a stopped run resumes where it left off
    ckpt = out_path + ".partial.jsonl"
    done = {}
    if os.path.exists(ckpt):
        for line in open(ckpt, encoding="utf-8"):
            if line.strip():
                row = json.loads(line)
                done[row["url"]] = row
    ck = open(ckpt, "a", encoding="utf-8")
    results = []
    for c in meta:
        if c["url"] in done:
            results.append(done[c["url"]])
            continue
        if c.get("error") or not c.get("file"):
            results.append({**c, "status": "download_failed"})
            continue
        t0 = time.time()
        r = match.match_clip(eps, c["file"])
        status, keep, cold = classify(r)
        row = {**c, "status": status, "match_s": round(time.time() - t0, 1),
               "clip_dur": r["clip_dur"], "pieces": r["pieces"],
               "kept": keep, "cold_open": cold}
        results.append(row)
        ck.write(json.dumps(row, ensure_ascii=False) + "\n")
        ck.flush()
        print(f"{status:14s} {c['platform']:8s} {c['url']}")
    ck.close()
    # dedupe kept pieces into moments
    moments = []
    for r in results:
        for p in r.get("kept", []):
            for m in moments:
                if m["ep"] == p["ep"] and overlap(m, p) > 0.5:
                    m["uploads"].append(r["url"])
                    m["uploaders"].add(r.get("uploader_id") or r.get("channel"))
                    m["platforms"].add(r["platform"])
                    break
            else:
                moments.append({"ep": p["ep"], "ep_start": p["ep_start"], "ep_end": p["ep_end"],
                                "uploads": [r["url"]], "platforms": {r["platform"]},
                                "uploaders": {r.get("uploader_id") or r.get("channel")}})
    for m in moments:
        m["platforms"], m["uploaders"] = sorted(m["platforms"]), sorted(map(str, m["uploaders"]))
    json.dump({"clips": results, "moments": moments}, open(out_path, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(len(moments), "distinct moments ->", out_path)


if __name__ == "__main__":
    main(*sys.argv[1:4])
