"""The two steps.

plan:  moments -> plan.json (moments, sections, splits) + sections.csv (what to download / run Stage 1 on)
build: plan.json + Stage 1 output (+ optional replay data) -> windows.csv, dropped.csv, summary.md
"""
import collections
import csv
import json
import os

from dataset_builder.labels import (label_window, moment_weight, peak_spans, replay_max,
                                    window_starts)
from dataset_builder.sections import hms, plan_sections
from dataset_builder.split import split_episodes
from dataset_builder.stage1 import load_section

WINDOW_COLS = ["window_id", "podcast", "ep", "split", "section_id", "section_kind", "start", "end",
               "sec_start", "sec_end", "label", "neg_kind", "weight", "cover", "moment_id",
               "n_uploaders", "rel_views", "replay_max", "n_sentences", "n_words", "speech_s", "n_laughs"]
DROP_COLS = ["window_id", "podcast", "ep", "section_id", "start", "end", "reason", "cover", "moment_id"]


def _write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def _write_csv(path, cols, rows):
    # utf-8-sig so Excel shows Arabic correctly
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def make_plan(episodes, moments, cfg, out_dir, previous_splits=None):
    os.makedirs(out_dir, exist_ok=True)
    missing = sorted({(m["podcast"], m["ep"]) for m in moments
                      if (episodes.get((m["podcast"], m["ep"])) or {}).get("duration") is None})
    sections, ep_stats = plan_sections(episodes, moments, cfg)
    splits = split_episodes({(m["podcast"], m["ep"]) for m in moments}, cfg, previous_splits)
    for s in sections:
        s["split"] = splits[f"{s['podcast']}/{s['ep']}"]
    plan = {"config": cfg, "moments": moments, "sections": sections, "splits": splits,
            "episode_stats": ep_stats,
            "episodes_without_duration": [f"{p}/{e}" for p, e in missing]}
    _write_json(os.path.join(out_dir, "plan.json"), plan)
    _write_json(os.path.join(out_dir, "splits.json"), splits)
    rows = [dict(s, start_hms=hms(s["start"]), end_hms=hms(s["end"]),
                 yt_dlp_section=f"*{hms(s['start'])}-{hms(s['end'])}") for s in sections]
    _write_csv(os.path.join(out_dir, "sections.csv"),
               ["section_id", "podcast", "ep", "split", "kind", "start", "end", "duration",
                "start_hms", "end_hms", "n_moments", "url", "yt_dlp_section"], rows)
    by_kind = collections.Counter(s["kind"] for s in sections)
    secs_total = sum(s["duration"] for s in sections)
    secs = collections.Counter()  # by kind
    for s in sections:
        secs[s["kind"]] += s["duration"]
    summary = {"moments": len(moments), "episodes": len(splits),
               "whole_episodes": by_kind["whole"], "clip_sections": by_kind["clip"],
               "random_sections": by_kind["random"],
               "stage1_hours": round(secs_total / 3600, 2),
               "full_episode_hours": round(sum(v["duration"] or 0 for v in ep_stats.values()) / 3600, 2),
               "whole_episode_hours": round(secs["whole"] / 3600, 2),
               "clip_section_hours": round(secs["clip"] / 3600, 2),
               "random_section_hours": round(secs["random"] / 3600, 2),
               "random_target_hours": round(sum(v["random_target_s"] for v in ep_stats.values()) / 3600, 2),
               "episodes_without_duration": len(missing),
               "split_episodes": dict(collections.Counter(splits.values()))}
    return plan, summary


def build(plan, stage1_root, out_dir, replay=None, cfg=None):
    cfg = cfg or plan["config"]
    replay = replay or {}
    os.makedirs(out_dir, exist_ok=True)
    by_ep = collections.defaultdict(list)
    for m in plan["moments"]:
        by_ep[(m["podcast"], m["ep"])].append(m)
    weights = {m["moment_id"]: moment_weight(m, cfg) for m in plan["moments"]}
    rows, dropped, warnings = [], [], []
    missing_stage1 = []
    for sec in plan["sections"]:
        s1 = load_section(stage1_root, sec, cfg)
        if s1 is None:
            missing_stage1.append(sec["section_id"])
            continue
        dur = s1.episode.get("duration")
        if cfg["stage1_clock"] == "section" and dur is not None and abs(dur - sec["duration"]) > 2.0:
            warnings.append(f"{sec['section_id']}: Stage 1 duration {dur} s but section is {sec['duration']} s")
        ms = by_ep[(sec["podcast"], sec["ep"])]
        bins = replay.get(sec["ep"], [])
        peaks = peak_spans(bins, cfg["replay_peak_value"])
        for t in window_starts(sec["start"], sec["end"], cfg["window_s"], cfg["step_s"]):
            end = t + cfg["window_s"]
            label, reason, m, cover = label_window(t, end, ms, peaks, cfg)
            wid = f"{sec['ep']}@{t:g}"
            if label is None:
                dropped.append({"window_id": wid, "podcast": sec["podcast"], "ep": sec["ep"],
                                "section_id": sec["section_id"], "start": t, "end": end, "reason": reason,
                                "cover": cover, "moment_id": m["moment_id"] if m else ""})
                continue
            row = {"window_id": wid, "podcast": sec["podcast"], "ep": sec["ep"], "split": sec["split"],
                   "section_id": sec["section_id"], "section_kind": sec["kind"], "start": t, "end": end,
                   "sec_start": round(t - s1.offset, 3), "sec_end": round(end - s1.offset, 3),
                   "label": label, "cover": cover, "replay_max": replay_max(t, end, bins)}
            if label == 1:
                row.update(neg_kind="", weight=weights[m["moment_id"]], moment_id=m["moment_id"],
                           n_uploaders=m["n_uploaders"], rel_views=m.get("rel_views"))
            else:
                near = any(max(m["start"] - end, t - m["end"]) <= cfg["nearby_s"] for m in ms)
                row.update(neg_kind="nearby" if near else "random", weight=1.0,
                           moment_id="", n_uploaders="", rel_views="")
            row.update(s1.stats(t, end))
            rows.append(row)
    _write_csv(os.path.join(out_dir, "windows.csv"), WINDOW_COLS, rows)
    _write_csv(os.path.join(out_dir, "dropped.csv"), DROP_COLS, dropped)
    summary = _summary(plan, rows, dropped, missing_stage1, warnings, replay)
    with open(os.path.join(out_dir, "summary.md"), "w", encoding="utf-8") as f:
        f.write(summary)
    return rows, dropped, summary


def _summary(plan, rows, dropped, missing_stage1, warnings, replay):
    c = collections.Counter()
    for r in rows:
        key = "pos" if r["label"] == 1 else r["neg_kind"]
        c[(r["split"], key)] += 1
    pos_moments = {r["moment_id"] for r in rows if r["label"] == 1}
    no_window = [m["moment_id"] for m in plan["moments"] if m["moment_id"] not in pos_moments]
    lines = ["# Scorer window table", "",
             f"Sections in plan: {len(plan['sections'])}; with Stage 1: {len(plan['sections']) - len(missing_stage1)}; "
             f"missing Stage 1: {len(missing_stage1)}",
             f"Episodes with replay data: {len({s['ep'] for s in plan['sections']} & set(replay))} "
             f"of {len({s['ep'] for s in plan['sections']})}", "",
             "| split | positives | nearby negatives | random negatives |", "|---|---|---|---|"]
    for sp in ("train", "val", "test"):
        lines.append(f"| {sp} | {c[(sp, 'pos')]} | {c[(sp, 'nearby')]} | {c[(sp, 'random')]} |")
    dc = collections.Counter(d["reason"] for d in dropped)
    lines += ["", f"Kept windows: {len(rows)}. Dropped: {len(dropped)} "
              f"(partial {dc['partial']}, replay_peak {dc['replay_peak']}).",
              f"Moments with at least one positive window: {len(pos_moments)} of {len(plan['moments'])}.",
              "", "## Warnings", ""]
    warn = []
    if no_window:
        warn.append(f"{len(no_window)} moments got no positive window (no Stage 1 yet, or too short "
                    f"for the cover rule): {', '.join(no_window[:10])}{' ...' if len(no_window) > 10 else ''}")
    warn += warnings[:20]
    lines += [f"- {w}" for w in warn] or ["- none"]
    return "\n".join(lines) + "\n"
