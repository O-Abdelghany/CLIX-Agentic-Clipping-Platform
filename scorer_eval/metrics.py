"""Small, model-free math used by the evaluation. Stdlib only.

- ranks / spearman / kendall_tau_b: does the model ORDER windows like the replay graph does?
- auc: does the model score clipped windows above unclipped ones?
- pick_top: turn overlapping window scores into k separate picks (non-maximum suppression).
"""
import math


def ranks(xs):
    """Average ranks (1 = smallest). Ties share the mean of their positions."""
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for t in range(i, j + 1):
            r[order[t]] = avg
        i = j + 1
    return r


def _pearson(x, y):
    n = len(x)
    mx, my = sum(x) / n, sum(y) / n
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    if sxx == 0 or syy == 0:
        return None                      # one side is constant: no ordering to compare
    return sxy / math.sqrt(sxx * syy)


def spearman(x, y):
    """Spearman rho: Pearson correlation of the ranks. -1..1, 0 = no relation. None if undefined."""
    if len(x) < 3:
        return None
    return _pearson(ranks(x), ranks(y))


def kendall_tau_b(x, y):
    """Kendall tau-b: (agreeing pairs - disagreeing pairs), corrected for ties. -1..1. O(n^2)."""
    n = len(x)
    if n < 3:
        return None
    conc = disc = tx = ty = 0
    for i in range(n):
        for j in range(i + 1, n):
            dx = x[i] - x[j]
            dy = y[i] - y[j]
            if dx == 0 and dy == 0:
                continue
            if dx == 0:
                tx += 1
            elif dy == 0:
                ty += 1
            elif (dx > 0) == (dy > 0):
                conc += 1
            else:
                disc += 1
    denom = math.sqrt((conc + disc + tx) * (conc + disc + ty))
    return (conc - disc) / denom if denom else None


def auc(pos, neg):
    """Chance that a random positive scores above a random negative (ties count half). 0.5 = random."""
    if not pos or not neg:
        return None
    r = ranks(list(pos) + list(neg))
    rp = sum(r[:len(pos)])
    return (rp - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg))


def overlap(a0, a1, b0, b1):
    return max(0.0, min(a1, b1) - max(a0, b0))


def pick_top(windows, k, max_overlap_s=0.0):
    """windows: list of (start, end, score). Greedy non-maximum suppression:
    take the best window, then the best one that overlaps every earlier pick by <= max_overlap_s, ...
    Without this, the top 5 would be 5 shifted copies of the same moment (windows overlap by 45 s).
    Ties are broken by earlier start, so results are repeatable."""
    order = sorted(windows, key=lambda w: (-w[2], w[0]))
    picks = []
    for w in order:
        if len(picks) >= k:
            break
        if all(overlap(w[0], w[1], p[0], p[1]) <= max_overlap_s for p in picks):
            picks.append(w)
    return picks
