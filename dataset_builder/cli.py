"""Command line.

Step A, plan (before Stage 1): which parts of which episodes to download and run Stage 1 on.
  python -m dataset_builder plan --results data_collection/results_kamel.json --podcast kamel \
      --episodes data_collection/full/episodes.json \
      --engagement data_collection/results_kamel_engagement.json --out dataset/plan
  or, for the merged teammate files:
  python -m dataset_builder plan --merged merged/moments.json --clips merged/all_clips.json --out dataset/plan

Step B, build (after Stage 1 ran on the sections in sections.csv):
  python -m dataset_builder build --plan dataset/plan/plan.json --stage1 dataset/stage1 \
      --replay replay/heatmaps --out dataset/table

Testing without real Stage 1:
  python -m dataset_builder fake-stage1 --plan dataset/plan/plan.json --out dataset/stage1_fake
"""
import argparse
import json
import os

from dataset_builder.build import build, make_plan
from dataset_builder.config import load_config
from dataset_builder.fake_stage1 import write_fake_stage1
from dataset_builder.inputs import load_merged, load_replay, load_results


def main(argv=None):
    ap = argparse.ArgumentParser(prog="dataset_builder", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--results", action="append", default=[],
                   help="results_<podcast>.json; repeat with --podcast for several podcasts")
    p.add_argument("--podcast", action="append", default=[])
    p.add_argument("--engagement", action="append", default=[],
                   help="optional results_<podcast>_engagement.json, same order as --results")
    p.add_argument("--episodes", help="episode list with durations (data_collection/full/episodes.json)")
    p.add_argument("--merged", help="merged/moments.json from teammate_kit/merge.py")
    p.add_argument("--clips", help="merged/all_clips.json (for engagement)")
    p.add_argument("--previous-splits", help="splits.json from an earlier plan, to keep episodes in their split")
    p.add_argument("--config")
    p.add_argument("--out", required=True)
    b = sub.add_parser("build")
    b.add_argument("--plan", required=True)
    b.add_argument("--stage1", required=True, help="folder with <section_id>/stage1/ inside")
    b.add_argument("--replay", help="replay/heatmaps folder (optional)")
    b.add_argument("--config", help="override the config saved in the plan")
    b.add_argument("--out", required=True)
    f = sub.add_parser("fake-stage1")
    f.add_argument("--plan", required=True)
    f.add_argument("--out", required=True)
    a = ap.parse_args(argv)

    if a.cmd == "plan":
        cfg = load_config(a.config)
        episodes, moments = {}, []
        if a.merged:
            e, m = load_merged(a.merged, a.clips, cfg["min_account_clips"])
            episodes.update(e)
            moments += m
        if a.results:
            if len(a.podcast) != len(a.results) or not a.episodes:
                ap.error("each --results needs a --podcast, and --episodes is required")
            eng = a.engagement + [None] * (len(a.results) - len(a.engagement))
            for r, pod, en in zip(a.results, a.podcast, eng):
                e, m = load_results(r, pod, a.episodes, en, cfg["min_account_clips"])
                episodes.update(e)
                moments += m
        if not moments:
            ap.error("no moments: give --results or --merged")
        prev = None
        if a.previous_splits:
            with open(a.previous_splits, encoding="utf-8") as fh:
                prev = json.load(fh)
        _, summary = make_plan(episodes, moments, cfg, a.out, prev)
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        print("->", os.path.join(a.out, "sections.csv"))
    elif a.cmd == "build":
        with open(a.plan, encoding="utf-8") as fh:
            plan = json.load(fh)
        cfg = load_config(a.config) if a.config else plan["config"]
        _, _, summary = build(plan, a.stage1, a.out, load_replay(a.replay), cfg)
        print(summary)
    else:
        with open(a.plan, encoding="utf-8") as fh:
            write_fake_stage1(json.load(fh), a.out)
        print("fake Stage 1 written to", a.out)
