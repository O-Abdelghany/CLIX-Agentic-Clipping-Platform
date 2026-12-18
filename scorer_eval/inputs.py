"""Read the inputs.

scores CSV (one per scorer version), columns:
    ep, start, end, score          (ep = YouTube video id, times = episode seconds)
    "episode" or "video_id" are accepted instead of "ep". Extra columns are ignored.
plan.json from dataset_builder: moments (clipper truth) + splits ("podcast/ep" -> train/val/test).
splits.json (optional): overrides the plan's splits.
windows.csv (optional) from dataset_builder build: window labels for the AUC metric.
replay heatmaps: dataset_builder.inputs.load_replay (folder of <video_id>.json).
"""
import csv
import json

EP_KEYS = ("ep", "episode", "video_id")


def _ep(row):
    for k in EP_KEYS:
        if row.get(k):
            return row[k].strip()
    raise ValueError(f"row has no episode column (one of {EP_KEYS}): {row}")


def read_scores(path):
    """{ep: [(start, end, score), ...]} sorted by start. Rows with an empty score are an error."""
    out = {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            out.setdefault(_ep(row), []).append(
                (float(row["start"]), float(row["end"]), float(row["score"])))
    for ep in out:
        out[ep].sort()
    return out


def read_plan(path, splits_path=None):
    """Returns (moments_by_ep {ep: [moment]}, split_by_ep {ep: split})."""
    with open(path, encoding="utf-8") as f:
        plan = json.load(f)
    splits = plan["splits"]
    if splits_path:
        with open(splits_path, encoding="utf-8") as f:
            splits = json.load(f)
    split_by_ep = {k.split("/", 1)[1]: v for k, v in splits.items()}
    moments = {}
    for m in plan["moments"]:
        moments.setdefault(m["ep"], []).append(m)
    return moments, split_by_ep


def read_labels(path):
    """{(ep, start): label} from dataset_builder windows.csv (dropped windows are simply absent)."""
    out = {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            out[(row["ep"], round(float(row["start"]), 3))] = int(row["label"])
    return out
