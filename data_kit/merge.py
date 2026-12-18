"""Merge the files teammates send (output/share/<person>__<podcast>.json) into one dataset.

Usage:  python merge.py <folder with the received .json files> <output folder>

Writes to the output folder:
  all_clips.json   every candidate clip with its status, metadata, person and podcast
  moments.json     one row per distinct moment (the training labels), deduped across people
  moments.csv      the same, easy to open in Excel
  summary.md       counts per podcast and person, plus warnings to look at
"""
import csv
import glob
import json
import os
import sys

SCHEMA = "clix-clips/1"
REQUIRED = ("schema", "person", "podcast", "episodes", "clips", "moments", "settings")


def overlap(a, b):
    inter = min(a["ep_end"], b["ep_end"]) - max(a["ep_start"], b["ep_start"])
    return inter / max(1e-9, min(a["ep_end"] - a["ep_start"], b["ep_end"] - b["ep_start"]))


def load(path, warnings):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    missing = [k for k in REQUIRED if k not in d]
    if missing or d.get("schema") != SCHEMA:
        warnings.append(f"SKIPPED {os.path.basename(path)}: not a kit file (missing {missing}, schema {d.get('schema')})")
        return None
    return d


def main(in_dir, out_dir):
    warnings, files = [], sorted(glob.glob(os.path.join(in_dir, "*.json")))
    packs = [p for p in (load(f, warnings) for f in files) if p]
    if not packs:
        sys.exit(f"No kit files found in {in_dir}")
    settings0 = packs[0]["settings"]
    for p in packs:
        if p["settings"] != settings0:
            warnings.append(f"{p['person']}/{p['podcast']['slug']}: different matching settings "
                            f"{p['settings']} (expected {settings0}). Check their kit version.")
        if not p.get("spotcheck"):
            warnings.append(f"{p['person']}/{p['podcast']['slug']}: no spot-check was run")
    # the same podcast collected by two people is allowed; its clips and moments are merged
    by_podcast = {}
    for p in packs:
        by_podcast.setdefault(p["podcast"]["slug"], []).append(p)
    for slug, ps in by_podcast.items():
        if len(ps) > 1:
            warnings.append(f"podcast {slug} was sent by {', '.join(x['person'] for x in ps)}: merged, duplicates removed")

    # 1. clips: one row per URL (same clip found by two people = one row)
    clips = {}
    for p in packs:
        for c in p["clips"]:
            key = c["url"]
            row = dict(c, podcast=p["podcast"]["slug"], person=p["person"])
            old = clips.get(key)
            if old is None or (not old.get("kept") and c.get("kept")):
                clips[key] = row
    # 2. moments: same episode + >50% overlap = one moment, across people too
    moments = []
    for p in packs:
        for m in p["moments"]:
            for o in moments:
                if o["ep"] == m["ep"] and overlap(o, m) > 0.5:
                    for k in ("uploads", "platforms", "uploaders"):
                        o[k] = sorted(set(o[k]) | set(m[k]))
                    o["people"] = sorted(set(o["people"]) | {p["person"]})
                    break
            else:
                moments.append({"podcast": p["podcast"]["slug"], "ep": m["ep"], "ep_start": m["ep_start"],
                                "ep_end": m["ep_end"], "uploads": sorted(set(m["uploads"])),
                                "platforms": sorted(set(m["platforms"])), "uploaders": sorted(set(m["uploaders"])),
                                "people": [p["person"]]})
    for i, m in enumerate(moments, 1):
        m["moment_id"] = f"{m['podcast']}_{m['ep']}_{int(m['ep_start'])}"
        m["n_uploaders"] = len(m["uploaders"])
        best = [clips[u] for u in m["uploads"] if u in clips]
        m["max_views"] = max((c.get("views") or 0 for c in best), default=0)
    episodes = {}
    for p in packs:
        for e in p["episodes"]:
            episodes.setdefault((p["podcast"]["slug"], e["id"]), dict(e, podcast=p["podcast"]["slug"]))

    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "all_clips.json"), "w", encoding="utf-8") as f:
        json.dump(list(clips.values()), f, ensure_ascii=False, indent=1)
    with open(os.path.join(out_dir, "moments.json"), "w", encoding="utf-8") as f:
        json.dump({"episodes": list(episodes.values()), "moments": moments}, f, ensure_ascii=False, indent=1)
    cols = ["moment_id", "podcast", "ep", "ep_start", "ep_end", "n_uploaders", "max_views", "platforms", "people", "uploads"]
    with open(os.path.join(out_dir, "moments.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for m in moments:
            w.writerow([";".join(m[c]) if isinstance(m[c], list) else m[c] for c in cols])

    lines = ["# Merged clip dataset", "", f"Files merged: {len(packs)}", "",
             "| podcast | people | episodes | candidates | kept clips | moments | moments with >1 uploader | fan accounts |",
             "|---|---|---|---|---|---|---|---|"]
    for slug, ps in sorted(by_podcast.items()):
        cs = [c for c in clips.values() if c["podcast"] == slug]
        ms = [m for m in moments if m["podcast"] == slug]
        eps = [e for e in episodes.values() if e["podcast"] == slug]
        lines.append(f"| {slug} | {', '.join(sorted({x['person'] for x in ps}))} | {len(eps)} | {len(cs)} | "
                     f"{sum(1 for c in cs if c.get('kept'))} | {len(ms)} | {sum(m['n_uploaders'] > 1 for m in ms)} | "
                     f"{len({str(c.get('account')) for c in cs if c.get('source') in ('fan', 'multi') and c.get('kept')})} |")
    lines += ["", f"Total moments: {len(moments)}", "", "## Warnings", ""] + \
             ([f"- {w}" for w in warnings] or ["- none"])
    with open(os.path.join(out_dir, "summary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
