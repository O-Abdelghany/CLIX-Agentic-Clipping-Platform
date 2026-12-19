"""Count results per podcast, platform and source.

Usage: python summarize.py results_kamel.json results_waie.json ...
"""
import collections
import json
import sys


def main(paths):
    for path in paths:
        res = json.load(open(path, encoding="utf-8"))
        clips, moments = res["clips"], res["moments"]
        print(f"\n## {path}: {len(clips)} candidates, {len(moments)} distinct moments")
        table = collections.defaultdict(collections.Counter)
        for c in clips:
            table[(c["platform"], c.get("source", "?"))][c["status"]] += 1
        statuses = sorted({s for t in table.values() for s in t})
        print("| platform | source | " + " | ".join(statuses) + " |")
        print("|---" * (len(statuses) + 2) + "|")
        for (plat, src), t in sorted(table.items()):
            print(f"| {plat} | {src} | " + " | ".join(str(t.get(s, 0)) for s in statuses) + " |")
        eps = collections.Counter(m["ep"] for m in moments)
        multi = sum(len(m["uploaders"]) > 1 for m in moments)
        cross = sum(len(m["platforms"]) > 1 for m in moments)
        print(f"moments per episode: min {min(eps.values(), default=0)}, max {max(eps.values(), default=0)}, "
              f"episodes with moments {len(eps)}; moments with >1 uploader {multi}; on >1 platform {cross}")


if __name__ == "__main__":
    main(sys.argv[1:])
