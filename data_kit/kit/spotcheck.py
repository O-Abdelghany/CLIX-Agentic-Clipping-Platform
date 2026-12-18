"""Independent check of matched pieces, using the raw waveform (not the fingerprint).

For a 10 s window in the middle of each kept piece, cut the same span from the episode
(+-1 s) and compute the normalized cross-correlation of the two waveforms at 8 kHz.
The same recording gives a clear peak (> 0.3); unrelated audio stays near 0.
Also prints a YouTube link that opens the episode at the matched second, for a manual check.

Usage: python spotcheck.py results.json cache/episodes
"""
import glob
import json
import subprocess
import sys

import numpy as np
import scipy.signal as ss  # noqa

SR = 8000


_whole = {}


def cut(path, start, dur):
    """Decode the whole file once (cached) and slice it. Fast seeking (-ss before -i) lands
    seconds off in the HLS-built .mp4 episodes, so we never seek inside the file."""
    if path not in _whole:
        if len(_whole) > 4:                 # clips are small; this keeps memory low anyway
            _whole.clear()
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR),
                              "-f", "s16le", "-"], capture_output=True, check=True).stdout
        _whole[path] = np.frombuffer(raw, np.int16).astype(np.float64)
    x = _whole[path][int(max(start, 0) * SR):int((max(start, 0) + dur) * SR)]
    return x - x.mean() if len(x) else x


def envelope(x):
    """Log energy in 24 mel-like bands every 32 ms, each band normalized over time."""
    f, t, S = ss.stft(x, SR, nperseg=512, noverlap=256)
    edges = np.geomspace(100, 3800, 25)
    E = np.stack([S[(f >= lo) & (f < hi)].__abs__().__pow__(2).sum(0)
                  for lo, hi in zip(edges[:-1], edges[1:])])
    E = np.log(E + 1e-3)
    return (E - E.mean(1, keepdims=True)) / (E.std(1, keepdims=True) + 1e-9)


def waveform_check(clip_file, ep_file, clip_t, ep_t, dur=10.0, slack=1.0):
    """Best Pearson correlation of the two spectral envelopes within +-1 s (independent
    of the fingerprint bits: continuous values, different bands, no binarizing)."""
    a = cut(clip_file, clip_t, dur)
    b = cut(ep_file, ep_t - slack, dur + 2 * slack)
    if len(a) < SR or len(b) < len(a):
        return None, None
    A, B = envelope(a), envelope(b)
    n = A.shape[1]
    best = max((float(np.mean(A * B[:, k:k + n])), k) for k in range(B.shape[1] - n + 1))
    return best[0], round(best[1] * 256 / SR - slack, 3)


def main(results_path, ep_dir):
    res = json.load(open(results_path, encoding="utf-8"))
    rows = []
    for c in res["clips"]:
        for p in c.get("kept", []):
            mid = (p["clip_start"] + p["clip_end"]) / 2
            ep_file = [f for f in glob.glob(f"{ep_dir}/{p['ep']}.*") if not f.endswith((".json", ".npy", ".part"))][0]
            try:
                ncc, lag = waveform_check(c["file"], ep_file, mid - 5, mid - 5 + p["shift"])
                wrong, _ = waveform_check(c["file"], ep_file, mid - 5, mid - 5 + p["shift"] + 300)
            except subprocess.CalledProcessError as e:   # unreadable file: record it, keep going
                print("ffmpeg failed:", e.cmd[-7], c["url"])
                ncc, lag, wrong = None, 0.0, None
            rows.append({"clip": c["url"], "ep": p["ep"], "ep_start": p["ep_start"],
                         "ep_end": p["ep_end"], "corr": ncc, "lag_s": lag, "corr_wrong_place": wrong,
                         "link": f"https://www.youtube.com/watch?v={p['ep']}&t={int(p['ep_start'])}s"})
            print(f"corr={ncc if ncc is None else round(ncc,2)} (wrong place {wrong if wrong is None else round(wrong,2)}) lag={lag:+.3f}s  {c['url']}  -> {rows[-1]['link']}")
    json.dump(rows, open(results_path.replace(".json", "_spotcheck.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
