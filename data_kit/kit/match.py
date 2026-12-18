"""Find where a short clip comes from inside long episodes, by audio only.

How it works (plain code, no model, no transcript):
1. Decode audio to mono 8 kHz with FFmpeg.
2. Turn it into an "audio fingerprint": every 32 ms, 16 bits that say whether
   the energy pattern across 17 frequency bands goes up or down over time.
   Loudness, codec and EQ changes barely change these bits.
3. Cut the clip into 4-second chunks (step 2 s). For each chunk, slide it
   along every episode and measure the share of equal bits (FFT makes this fast).
   Random audio agrees ~50%; the same audio agrees far more.
4. Chunks that agree strongly, in the same episode, with the same time shift,
   form one continuous "piece". A compilation gives several pieces.

Usage:
  python match.py index <episode_audio_dir>            # build fingerprints (.npy)
  python match.py match <episode_audio_dir> <clip_file> # print pieces as JSON
"""
import json
import os
import subprocess
import sys

import numpy as np
import scipy.fft as sfft

SR = 8000
WIN = 512           # 64 ms
HOP = 256           # 32 ms -> 31.25 frames per second
FPS = SR / HOP
CHUNK_S, STEP_S = 4.0, 2.0
WEAK = 0.3          # |change in log energy| below this gives a neutral bit (0)
QUIET = 0.01        # frames 100x quieter than the median are silence
MIN_BITS = 0.3      # a chunk needs at least 30% non-neutral bits to be judged
MIN_AGREE = 0.60    # share of equal bits for a chunk to count as matched
MAX_SHIFT_JUMP = 0.4  # seconds; chunks with the same shift (within this) join one piece


def load_audio(path):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR),
         "-f", "s16le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32)


def fingerprint(x):
    """Return (frames, 16) array of +1/-1 bits."""
    n = 1 + (len(x) - WIN) // HOP
    if n < 2:
        return np.zeros((0, 16), np.int8)
    edges = np.geomspace(300, 3000, 18)
    bins = np.fft.rfftfreq(WIN, 1 / SR)
    band_of = np.digitize(bins, edges) - 1          # -1 or 17 = outside
    win = np.hanning(WIN).astype(np.float32)
    energies = np.empty((n, 17), np.float32)
    for start in range(0, n, 20000):                # blocks keep memory small
        idx = np.arange(start, min(n, start + 20000))[:, None] * HOP + np.arange(WIN)
        spec = np.abs(np.fft.rfft(x[idx] * win, axis=1)) ** 2
        for b in range(17):
            energies[start:start + len(idx), b] = spec[:, band_of == b].sum(1)
    e = np.log(energies + 1e-6)
    d = e[:, :-1] - e[:, 1:]                       # across frequency
    x = d[1:] - d[:-1]                              # across time
    bits = np.sign(x).astype(np.int8)
    bits[np.abs(x) < WEAK] = 0                       # too small to trust -> neutral
    total = energies.sum(1)
    quiet = total < np.median(total) * QUIET         # silence -> neutral
    bits[quiet[1:] | quiet[:-1]] = 0
    return bits


def index_episodes(ep_dir):
    for f in sorted(os.listdir(ep_dir)):
        if f.endswith((".m4a", ".mp4", ".webm", ".opus", ".mp3")) and not f.endswith(".part"):
            out = os.path.join(ep_dir, os.path.splitext(f)[0] + ".npy")
            if not os.path.exists(out):
                np.save(out, fingerprint(load_audio(os.path.join(ep_dir, f))))
                print("indexed", f)


class Episodes:
    """Fingerprints of all episodes, with their FFTs ready for fast sliding."""

    def __init__(self, ep_dir):
        self.L = int(CHUNK_S * FPS)
        self.fps = {f[:-4]: np.load(os.path.join(ep_dir, f))
                    for f in sorted(os.listdir(ep_dir)) if f.endswith(".npy")}
        longest = max(len(fp) for fp in self.fps.values())
        self.nfft = 1 << int(np.ceil(np.log2(longest + self.L)))   # one FFT size for all
        self.specs = {k: sfft.rfft(fp.astype(np.float32), n=self.nfft, axis=0, workers=-1)
                      .astype(np.complex64) for k, fp in self.fps.items()}

    def peaks(self, chunk, k=3):
        """Full search: the k best (episode_id, frame, agreement) per episode."""
        c = sfft.rfft(chunk[::-1].astype(np.float32), n=self.nfft, axis=0, workers=-1)
        n_bits = max(1, int(np.count_nonzero(chunk)))
        out = []
        for ep_id, spec in self.specs.items():
            corr = sfft.irfft((spec * c).sum(1), n=self.nfft, workers=-1)
            valid = corr[len(chunk) - 1:len(self.fps[ep_id])].copy()   # index = start frame
            for _ in range(k):
                t = int(np.argmax(valid))
                out.append((ep_id, t, float(valid[t] / n_bits + 1) / 2))
                valid[max(0, t - 31):t + 32] = -1e9        # next peak at least 1 s away
        return sorted(out, key=lambda o: -o[2])

    def check(self, chunk, ep_id, t):
        """Agreement of one chunk at one known episode frame (+-2 frames)."""
        fp, best = self.fps[ep_id], (ep_id, t, 0.0)
        n_bits = max(1, int(np.count_nonzero(chunk)))
        for tt in range(t - 2, t + 3):
            if 0 <= tt and tt + len(chunk) <= len(fp):
                a = float((chunk * fp[tt:tt + len(chunk)]).sum()) / n_bits / 2 + 0.5
                if a > best[2]:
                    best = (ep_id, tt, a)
        return best


FULL_EVERY = 3     # full search on every 3rd chunk; all chunks are then checked at voted shifts
AMBIGUOUS = 0.03   # a second place this close to the best one = repeated audio (music, jingle)


def match_clip(episodes, clip_path):
    fp = fingerprint(load_audio(clip_path)).astype(np.int16)
    L, step = episodes.L, int(STEP_S * FPS)
    starts = [s for s in range(0, max(1, len(fp) - L + 1), step)
              if np.count_nonzero(fp[s:s + L]) >= MIN_BITS * fp[s:s + L].size]
    # 1. full search on some chunks; every strong peak votes for an (episode, shift)
    votes = {}
    for i, s in enumerate(starts):
        if i % FULL_EVERY and s != starts[-1]:
            continue
        for ep, t, a in episodes.peaks(fp[s:s + L])[:5]:
            if a >= MIN_AGREE:
                key = (ep, round((t - s) / 8))               # 0.25 s bins
                old = votes.get(key, (0, t - s, 0.0))
                votes[key] = (old[0] + 1, t - s if a > old[2] else old[1], max(a, old[2]))
    shifts = [(ep, d) for (ep, _), (n, d, a) in votes.items() if n >= 2 or a >= 0.7]
    # 2. check every chunk at every voted shift; keep the best unless it is ambiguous
    chunks = []
    for s in starts:
        opts = sorted((episodes.check(fp[s:s + L], ep, s + d) for ep, d in shifts),
                      key=lambda o: -o[2])
        ep, t, agree = opts[0] if opts else (None, 0, 0.0)
        ambiguous = len(opts) > 1 and opts[1][2] >= MIN_AGREE and opts[1][2] >= agree - AMBIGUOUS \
            and not (opts[1][0] == ep and abs(opts[1][1] - t) < 8)
        chunks.append({"clip_t": s / FPS, "ep": ep, "ep_t": t / FPS, "agree": round(agree, 3),
                       "ambiguous": ambiguous, "ok": agree >= MIN_AGREE and not ambiguous})
    # join matched chunks with the same episode and time shift into pieces
    pieces = []
    for c in chunks:
        if not c["ok"]:
            continue
        shift = c["ep_t"] - c["clip_t"]
        p = pieces[-1] if pieces else None
        if p and p["ep"] == c["ep"] and abs(p["shift"] - shift) <= MAX_SHIFT_JUMP \
                and c["clip_t"] - p["clip_end"] <= STEP_S + 0.01:
            p["clip_end"] = c["clip_t"] + CHUNK_S
            p["agree"].append(c["agree"])
        else:
            pieces.append({"ep": c["ep"], "shift": shift, "clip_start": c["clip_t"],
                           "clip_end": c["clip_t"] + CHUNK_S, "agree": [c["agree"]]})
    for p in pieces:
        refine(episodes, fp, p)
        p["ep_start"] = round(p["clip_start"] + p["shift"], 2)
        p["ep_end"] = round(p["clip_end"] + p["shift"], 2)
        p["mean_agree"] = round(float(np.mean(p.pop("agree"))), 3)
        p["shift"] = round(p["shift"], 2)
        p["clip_start"], p["clip_end"] = round(p["clip_start"], 2), round(p["clip_end"], 2)
    return {"clip": os.path.basename(clip_path), "clip_dur": round(len(fp) / FPS, 2),
            "chunks": chunks, "pieces": pieces}


def refine(episodes, fp, p):
    """Sharpen piece edges to ~0.1 s using per-frame agreement at the known shift."""
    ep_fp = episodes.fps[p["ep"]]
    shift_f = int(round(p["shift"] * FPS))
    lo, hi = max(0, -shift_f), min(len(fp), len(ep_fp) - shift_f)
    num = (fp[lo:hi] * ep_fp[lo + shift_f:hi + shift_f]).sum(1)
    den = np.count_nonzero(fp[lo:hi], axis=1)
    box = np.ones(31)                                    # ~1 s smoothing
    agree = np.convolve(num, box, "same") / np.maximum(np.convolve(den, box, "same"), 1) / 2 + 0.5
    good = agree >= MIN_AGREE
    # only move the two outer edges: look 2 s outside to 4 s inside each chunk-level edge
    # (inside the piece, pauses can dip below the threshold and must not cut it)
    def first_good(a, b):
        idx = np.flatnonzero(good[max(a, 0):max(min(b, len(good)), 0)])
        return idx + max(a, 0) if len(idx) else None
    s0, e0 = int(p["clip_start"] * FPS) - lo, int(p["clip_end"] * FPS) - lo
    left, right = first_good(s0 - 62, s0 + 125), first_good(e0 - 125, e0 + 62)
    if left is not None:
        p["clip_start"] = (left[0] + lo) / FPS
    if right is not None:
        p["clip_end"] = (right[-1] + 1 + lo) / FPS


if __name__ == "__main__":
    if sys.argv[1] == "index":
        index_episodes(sys.argv[2])
    else:
        print(json.dumps(match_clip(Episodes(sys.argv[2]), sys.argv[3]), indent=1))
