"""Cut sections into windows and give each window a label and a weight.

Label rules (one clock: seconds from episode start):
- 1 (positive): the window "mostly covers" a moment:
      overlap(window, moment) >= pos_min_cover x min(window length, moment length)
  The min() matters for short clips: a 40 s clip can fill at most 40 s of a 60 s window,
  so for it we ask that the window holds >= 80% of the clip. For long clips we ask that
  >= 80% of the window is inside the clip.
- 0 (negative): the window touches no moment (keeping neg_margin_s distance).
- dropped "partial": anything in between. We are not sure what it is, so it is not used.
- dropped "replay_peak": a negative that sits on a YouTube "most replayed" peak.
  People rewatched it, so it may be a good moment nobody clipped; calling it 0 would be wrong.
"""

from dataset_builder.sections import _covered, merge_spans


def overlap(a0, a1, b0, b1):
    return max(0.0, min(a1, b1) - max(a0, b0))


def window_starts(sec_start, sec_end, window_s, step_s):
    """Windows on ONE grid per episode (multiples of step_s), fully inside the section."""
    k = -(-sec_start // step_s)                 # ceil
    t = k * step_s
    out = []
    while t + window_s <= sec_end + 1e-6:
        out.append(round(t, 3))
        t += step_s
    return out


def replay_max(start, end, bins):
    vals = [v for s, e, v in bins if overlap(start, end, s, e) > 0]
    return round(max(vals), 3) if vals else None


def peak_spans(bins, min_value):
    return merge_spans([(s, e) for s, e, v in bins if v >= min_value], 0.0)


def label_window(start, end, moments, peaks, cfg):
    """Return (label or None, reason, best_moment or None, best_cover)."""
    w = end - start
    best, best_cover, touched = None, 0.0, False
    for m in moments:
        ov = overlap(start, end, m["start"], m["end"])
        if overlap(start, end, m["start"] - cfg["neg_margin_s"], m["end"] + cfg["neg_margin_s"]) > 0:
            touched = True
        cover = ov / min(w, m["end"] - m["start"]) if ov > 0 else 0.0
        if cover > best_cover:
            best, best_cover = m, cover
    if best is not None and best_cover >= cfg["pos_min_cover"]:
        return 1, "positive", best, round(best_cover, 3)
    if touched:
        return None, "partial", best, round(best_cover, 3)
    if _covered(peaks, start, end) >= cfg["replay_peak_min_overlap_s"]:
        return None, "replay_peak", None, 0.0
    return 0, "negative", None, 0.0


def moment_weight(m, cfg):
    """Positives start at 1.0.
    x (1 + uploader_boost per extra distinct uploader), capped at max_uploader_mult.
    x low_engagement_mult if the best upload got < rel_views_low of its account's usual views.
    x high_engagement_mult if it got >= rel_views_high. Unknown engagement changes nothing."""
    w = min(1.0 + cfg["uploader_boost"] * (max(1, m["n_uploaders"]) - 1), cfg["max_uploader_mult"])
    rv = m.get("rel_views")
    if rv is not None:
        if rv < cfg["rel_views_low"]:
            w *= cfg["low_engagement_mult"]
        elif rv >= cfg["rel_views_high"]:
            w *= cfg["high_engagement_mult"]
    return round(w, 3)
