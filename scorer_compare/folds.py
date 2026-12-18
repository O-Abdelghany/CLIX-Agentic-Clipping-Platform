"""Split episodes into k folds for cross-validation (always by EPISODE, never by window).

Why folds instead of one fixed test split: with 16 episodes a fixed 15% test split is 2-3 episodes,
which is a smoke test, not a result (one Kamel episode alone has 63 moments). With k folds every
episode is the test episode exactly once, for every option, so all options are compared on the
SAME 16 held-out episodes and the numbers rest on all the data.

For fold i: test = fold i; val = a few episodes from the other folds (for early stopping and
choosing settings); train = the rest. The few-shot LLM takes its examples only from that
fold's train episodes. Assignment is greedy and deterministic: episodes sorted by positive-window
count, each goes to the fold with the fewest positives so far, so no fold gets all the
clip-heavy episodes.
"""
import hashlib


def _h(*parts):
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:12], 16)


def make_folds(pos_by_ep, k=4, n_val=2, seed=7):
    """pos_by_ep: {ep: number of positive windows}. Returns [{"test": [...], "val": [...], "train": [...]}]."""
    eps = sorted(pos_by_ep, key=lambda e: (-pos_by_ep[e], _h(seed, e)))
    k = max(2, min(k, len(eps)))
    size = -(-len(eps) // k)
    buckets = [[] for _ in range(k)]
    for e in eps:
        open_b = [b for b in buckets if len(b) < size]
        min(open_b, key=lambda b: (sum(pos_by_ep[x] for x in b), len(b))).append(e)
    folds = []
    for i, test in enumerate(buckets):
        rest = [e for b in buckets[:i] + buckets[i + 1:] for e in b]
        cand = sorted((e for e in rest if pos_by_ep[e] > 0), key=lambda e: _h(seed, i, e))
        val = cand[:n_val]
        folds.append({"fold": i, "test": sorted(test), "val": sorted(val),
                      "train": sorted(e for e in rest if e not in val)})
    return folds
