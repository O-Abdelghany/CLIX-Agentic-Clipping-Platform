"""Evaluate one or more clip scorers on held-out episodes.

Run from the CLIX Code folder:
  python -m scorer_eval --scores C=runs/scorer_c/test_scores.csv --plan dataset/plan/plan.json ^
      --replay replay/heatmaps --windows dataset/table/windows.csv --out eval/run1

  Several versions at once:  --scores A=a.csv --scores B=b.csv --scores C=c.csv
  Other split:               --split val
Writes report.md, metrics.json, per_episode.csv into --out.
"""
import argparse
import csv
import json
import os

from dataset_builder.inputs import load_replay
from scorer_eval.config import load_config
from scorer_eval.evaluate import Episode, evaluate, metric_names
from scorer_eval.inputs import read_labels, read_plan, read_scores


def run(scorers, plan_path, out_dir, replay_path=None, windows_path=None, split="test",
        splits_path=None, cfg=None):
    """scorers: {name: scores_csv_path}. Returns the metrics dict that is also saved."""
    cfg = cfg or load_config()
    moments, split_by_ep = read_plan(plan_path, splits_path)
    replay = load_replay(replay_path)
    labels = read_labels(windows_path) if windows_path else None
    eps = sorted(ep for ep, sp in split_by_ep.items() if sp == split)
    scores = {name: read_scores(path) for name, path in scorers.items()}
    missing = {name: [ep for ep in eps if ep not in s] for name, s in scores.items()}
    use = [ep for ep in eps if all(ep in s for s in scores.values())]
    names = metric_names(cfg)
    result = {"split": split, "episodes": use, "episodes_in_split": eps, "config": cfg,
              "episodes_with_replay": [ep for ep in use if ep in replay],
              "missing_scores": {k: v for k, v in missing.items() if v}, "scorers": {}}
    rows = []
    for name, by_ep in scores.items():
        episodes = []
        for ep in use:
            wins = by_ep[ep]
            lab = [labels.get((ep, round(s, 3))) for s, _, _ in wins] if labels is not None else None
            episodes.append(Episode(ep, wins, moments.get(ep, []), replay.get(ep), lab, cfg))
        per_ep, model, rand = evaluate(episodes, {e.ep: [w[2] for w in by_ep[e.ep]] for e in episodes}, cfg)
        result["scorers"][name] = {n: {"model": model[n][0], "n_episodes": model[n][1],
                                       "random": rand[n]["mean"], "random_beats_model": rand[n]["beats_model"]}
                                   for n in names}
        rows += [dict(d, scorer=name) for d in per_ep]
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "metrics.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    cols = ["scorer", "ep", "n_windows", "n_moments"] + names
    with open(os.path.join(out_dir, "per_episode.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows({k: _fmt(v) for k, v in r.items()} for r in rows)
    with open(os.path.join(out_dir, "report.md"), "w", encoding="utf-8") as f:
        f.write(report(result, names))
    return result


def _fmt(v):
    return "" if v is None else (round(v, 4) if isinstance(v, float) else v)


def _cell(v, pct=False):
    if v is None:
        return "n/a"
    return f"{v * 100:.0f}%" if pct else f"{v:.3f}"


def report(result, names):
    lines = [f"# Scorer evaluation ({result['split']} split)", "",
             f"Episodes evaluated: {len(result['episodes'])} of {len(result['episodes_in_split'])} "
             f"in the split; with replay data: {len(result['episodes_with_replay'])}.",
             f"Random baseline: {result['config']['random_trials']} runs with random scores.", ""]
    for name, ms in result["scorers"].items():
        lines += [f"## {name}", "", "| metric | model | random | random >= model | episodes |",
                  "|---|---|---|---|---|"]
        for n in names:
            m = ms[n]
            lines.append(f"| {n} | {_cell(m['model'])} | {_cell(m['random'])} | "
                         f"{_cell(m['random_beats_model'], pct=True)} | {m['n_episodes']} |")
        lines.append("")
    lines += ["## Warnings", ""]
    warn = [f"{k}: no scores for {len(v)} episode(s): {', '.join(v[:10])}"
            for k, v in result["missing_scores"].items()]
    no_rep = sorted(set(result["episodes"]) - set(result["episodes_with_replay"]))
    if no_rep:
        warn.append(f"no replay data for {len(no_rep)} episode(s), replay metrics skip them: {', '.join(no_rep[:10])}")
    if len(result["episodes"]) < 5:
        warn.append(f"only {len(result['episodes'])} episode(s): treat these numbers as a smoke test, not a result")
    lines += [f"- {w}" for w in warn] or ["- none"]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="scorer_eval", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scores", action="append", required=True,
                    help="NAME=path.csv (columns ep,start,end,score); repeat for several versions")
    ap.add_argument("--plan", required=True, help="dataset_builder plan.json (moments + splits)")
    ap.add_argument("--splits", help="splits.json to use instead of the plan's")
    ap.add_argument("--replay", help="replay/heatmaps folder")
    ap.add_argument("--windows", help="dataset_builder windows.csv (labels for AUC)")
    ap.add_argument("--split", default="test", choices=["train", "val", "test"])
    ap.add_argument("--config")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    scorers = {}
    for s in a.scores:
        name, sep, path = s.partition("=")
        if not sep:
            name, path = os.path.splitext(os.path.basename(s))[0], s
        scorers[name] = path
    run(scorers, a.plan, a.out, a.replay, a.windows, a.split, a.splits, load_config(a.config))
    with open(os.path.join(a.out, "report.md"), encoding="utf-8") as f:
        print(f.read())
