"""Per-episode metrics, the random baseline, and the macro average over episodes.

One episode is scored like this:
1. The model gave a score to every window (start, end, score).
2. pick_top() turns those into k separate picks (best first).
3. Replay side: each window gets a "replay value" = time-weighted mean of the YouTube
   "most replayed" bins under it. The top replay_peak_top_frac of windows in this episode
   are "replay peaks". Metrics: Hit@1, precision@k (share of picks that are peaks),
   Spearman and Kendall (does the whole ordering match the replay graph?).
4. Clipper side: a pick "hits" a clipper moment if it covers it by >= clip_hit_min_cover
   (same cover rule as dataset_builder). Metrics: Hit@1, precision@k, recall@k
   (share of the episode's clipper moments found in the top k), and AUC on the
   windows.csv labels if they are given.
Episodes are then averaged with equal weight (macro average), as in Otani et al. CVPR 2019.
"""
import random

from scorer_eval.metrics import auc, kendall_tau_b, overlap, pick_top, spearman


def window_replay(start, end, bins):
    """Time-weighted mean of the bins under [start, end]; None if no bin overlaps."""
    tot = val = 0.0
    for s, e, v in bins:
        ov = overlap(start, end, s, e)
        tot += ov
        val += ov * v
    return val / tot if tot > 0 else None


def replay_bins_used(bins, cfg):
    """The first bin is inflated (people land at the start, the intro), so it is ignored by default."""
    bins = sorted(bins)
    return bins[1:] if cfg["ignore_first_replay_bin"] and bins else bins


def peak_threshold(values, top_frac):
    """Value a window must reach to be among the top `top_frac` of this episode's windows."""
    vals = sorted(values, reverse=True)
    n = max(1, round(top_frac * len(vals)))
    return vals[n - 1]


def clip_cover(start, end, m):
    ov = overlap(start, end, m["start"], m["end"])
    return ov / min(end - start, m["end"] - m["start"]) if ov > 0 else 0.0


class Episode:
    """Everything about one held-out episode that does not depend on the model's scores."""

    def __init__(self, ep, windows, moments, bins, labels, cfg):
        self.ep = ep
        self.spans = [(s, e) for s, e, _ in windows]
        self.moments = moments
        self.cfg = cfg
        # replay value + peak flag per window (None when there is no replay data)
        self.replay = None
        if bins:
            used = replay_bins_used(bins, cfg)
            vals = [window_replay(s, e, used) for s, e in self.spans]
            known = [v for v in vals if v is not None]
            if len(known) >= 3:
                thr = peak_threshold(known, cfg["replay_peak_top_frac"])
                self.replay = [(v, v is not None and v >= thr) for v in vals]
        # which clipper moments each window hits
        self.hits = [{i for i, m in enumerate(moments) if clip_cover(s, e, m) >= cfg["clip_hit_min_cover"]}
                     for s, e in self.spans]
        self.labels = labels           # list of 0/1/None per window, or None

    def metrics(self, scores, with_kendall=True):
        cfg = self.cfg
        ks = sorted(cfg["k"])
        windows = [(s, e, sc, i) for i, ((s, e), sc) in enumerate(zip(self.spans, scores))]
        picks = [w[3] for w in pick_top(windows, max(ks), cfg["nms_max_overlap_s"])]  # window indexes
        out = {"n_windows": len(scores), "n_moments": len(self.moments)}
        # replay side
        if self.replay is not None:
            known = [i for i in picks if self.replay[i][0] is not None]
            out["replay_hit@1"] = 1.0 if known and self.replay[known[0]][1] else 0.0
            for k in ks:
                top = known[:k]
                out[f"replay_precision@{k}"] = sum(self.replay[i][1] for i in top) / len(top) if top else None
            pairs = [(sc, rv[0]) for sc, rv in zip(scores, self.replay) if rv[0] is not None]
            xs, ys = [p[0] for p in pairs], [p[1] for p in pairs]
            out["spearman"] = spearman(xs, ys)
            if with_kendall:
                out["kendall"] = kendall_tau_b(xs, ys)
        # clipper side
        out["clip_hit@1"] = 1.0 if picks and self.hits[picks[0]] else 0.0
        for k in ks:
            top = picks[:k]
            out[f"clip_precision@{k}"] = sum(1 for i in top if self.hits[i]) / len(top) if top else None
            found = set().union(*(self.hits[i] for i in top)) if top else set()
            out[f"clip_recall@{k}"] = len(found) / len(self.moments) if self.moments else None
        if self.labels is not None:
            pos = [sc for sc, lb in zip(scores, self.labels) if lb == 1]
            neg = [sc for sc, lb in zip(scores, self.labels) if lb == 0]
            out["label_auc"] = auc(pos, neg)
        return out


METRIC_ORDER = ["replay_hit@1", "replay_precision@{k}", "spearman", "kendall",
                "clip_hit@1", "clip_precision@{k}", "clip_recall@{k}", "label_auc"]


def metric_names(cfg):
    out = []
    for m in METRIC_ORDER:
        if "{k}" in m:
            out += [m.format(k=k) for k in sorted(cfg["k"]) if not (k == 1 and "precision" in m)]
        else:
            out.append(m)
    return out


def macro(per_ep, names):
    """Mean over episodes that have the metric (None = not measurable there). Returns {name: (mean, n_eps)}."""
    out = {}
    for n in names:
        vals = [d[n] for d in per_ep if d.get(n) is not None]
        out[n] = (sum(vals) / len(vals), len(vals)) if vals else (None, 0)
    return out


def evaluate(episodes, scores_by_ep, cfg):
    """episodes: list of Episode. scores_by_ep: {ep: [score per window, same order as Episode.spans]}.
    Returns (per_episode rows, model macro, random summary).

    Random baseline: the same metrics with random scores, repeated random_trials times.
    For each metric we report the random mean and how often random did at least as well
    as the model ("random >= model"); a small share means the model's result is not luck.
    Kendall's random mean is 0 by symmetry, so it is not simulated (it is slow)."""
    names = metric_names(cfg)
    per_ep = []
    for e in episodes:
        d = e.metrics(scores_by_ep[e.ep])
        d["ep"] = e.ep
        per_ep.append(d)
    model = macro(per_ep, names)
    rng = random.Random(cfg["seed"])
    sums = {n: 0.0 for n in names}
    counts = {n: 0 for n in names}
    beats = {n: 0 for n in names}
    for _ in range(cfg["random_trials"]):
        rnd = [e.metrics([rng.random() for _ in e.spans], with_kendall=False) for e in episodes]
        m = macro(rnd, names)
        for n in names:
            v = m[n][0]
            if v is None:
                continue
            sums[n] += v
            counts[n] += 1
            if model[n][0] is not None and v >= model[n][0] - 1e-12:
                beats[n] += 1
    rand = {}
    for n in names:
        if n == "kendall":
            rand[n] = {"mean": 0.0 if model[n][0] is not None else None, "beats_model": None}
        elif counts[n]:
            rand[n] = {"mean": sums[n] / counts[n],
                       "beats_model": beats[n] / counts[n] if model[n][0] is not None else None}
        else:
            rand[n] = {"mean": None, "beats_model": None}
    return per_ep, model, rand
