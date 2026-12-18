"""Split by EPISODE, never by window.

Windows overlap (60 s long, every 15 s), so two neighbouring windows share 45 s of audio.
If one went to train and the other to test, the test score would be inflated. So every
window of an episode goes to the same split, and each podcast holds out whole episodes.

The assignment is a seeded shuffle of the sorted episode ids per podcast. If a previous
split file is given, episodes already in it keep their split; only new episodes are assigned.
"""
import random

from dataset_builder.sections import _seed


def split_episodes(episode_keys, cfg, previous=None):
    """episode_keys: iterable of (podcast, ep). Returns {"podcast/ep": "train"|"val"|"test"}."""
    previous = previous or {}
    by_pod = {}
    for podcast, ep in sorted(set(episode_keys)):
        by_pod.setdefault(podcast, []).append(ep)
    out = {}
    for podcast, eps in by_pod.items():
        keys = [f"{podcast}/{ep}" for ep in eps]
        kept = {k: previous[k] for k in keys if k in previous}
        new = [k for k in keys if k not in previous]
        random.Random(_seed(cfg["seed"], podcast, "split")).shuffle(new)
        n = len(keys)
        want = {"test": round(cfg["split"]["test"] * n), "val": round(cfg["split"]["val"] * n)}
        if n >= 3:                                 # every split gets at least one episode
            want = {k: max(1, v) for k, v in want.items()}
        else:
            want = {"test": 0, "val": 0}
        out.update(kept)
        for part in ("test", "val"):
            have = sum(1 for v in kept.values() if v == part)
            while have < want[part] and new:
                out[new.pop()] = part
                have += 1
        for k in new:
            out[k] = "train"
    return out
