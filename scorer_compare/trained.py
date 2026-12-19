"""Option 1, the trained scorer: a frozen pretrained text encoder + a small trained head.

    window text  --(frozen multilingual encoder, default Qwen/Qwen3-Embedding-0.6B)-->  1024 numbers  --PCA-->  64
    window numbers from Stage 1 (laughs, loudness, speed, turns ...)  --standardise-->  23
    [64 + 23]  --logistic regression (trained on clipper labels)-->  score 0..1

Why frozen encoder + head and not full fine-tuning: we have ~12 training episodes (~3,000 windows,
~400 positives). Fine-tuning 500M weights on that would memorise the training episodes. A frozen
encoder already "understands" Arabic/English text; the head only learns which kinds of windows
clippers pick. It trains in seconds, so retraining on more data is one command.

Balance: all negatives are kept; positive weights are scaled so positives weigh 1/3 of the
negatives in total (the 1:3 balance of the plan, without throwing data away). Each positive also
keeps its dataset_builder weight (more uploaders = higher).
"""
import json
import os
import pickle

import numpy as np

# Approved Dec 2026: Qwen3-Embedding-0.6B (MMTEB multilingual 64.3 vs bge-m3 59.6, same size, fits 8 GB).
# Needs sentence-transformers >= 2.7 and transformers >= 4.51. "BAAI/bge-m3" stays one setting away
# (config "backbone") for comparison; embeddings are cached per backbone, so both can be kept.
DEFAULT_BACKBONE = "Qwen/Qwen3-Embedding-0.6B"


def _cache_path(cache_dir, backbone, ep):
    return os.path.join(cache_dir, backbone.replace("/", "__"), f"{ep}.npy")


def embed_windows(windows_by_ep, backbone=DEFAULT_BACKBONE, cache_dir="runs/cache/emb", batch_size=32):
    """{ep: [window]} -> {ep: array (n_windows, dim)}. Cached per episode (the text never changes)."""
    out, todo = {}, []
    for ep, ws in windows_by_ep.items():
        p = _cache_path(cache_dir, backbone, ep)
        if os.path.exists(p):
            arr = np.load(p)
            if len(arr) == len(ws):
                out[ep] = arr
                continue
        todo.append(ep)
    if todo:
        from sentence_transformers import SentenceTransformer
        import torch
        model = SentenceTransformer(backbone, device="cuda" if torch.cuda.is_available() else "cpu")
        model.max_seq_length = 512
        if torch.cuda.is_available():
            model.half()
        for ep in todo:
            texts = [w["text"] or "(silence)" for w in windows_by_ep[ep]]
            arr = model.encode(texts, batch_size=batch_size, normalize_embeddings=True,
                               show_progress_bar=False, convert_to_numpy=True).astype(np.float32)
            os.makedirs(os.path.dirname(_cache_path(cache_dir, backbone, ep)), exist_ok=True)
            np.save(_cache_path(cache_dir, backbone, ep), arr)
            out[ep] = arr
    return out


def feature_names(windows_by_ep):
    for ws in windows_by_ep.values():
        if ws:
            return list(ws[0]["features"])
    return []


def numbers(ws, names):
    return np.array([[float(w["features"][n]) for n in names] for w in ws], dtype=np.float32)


class Head:
    """Standardise numbers, PCA the embedding, logistic regression on both."""

    def __init__(self, use_text=True, use_numbers=True, pca_dim=64, C=0.1, seed=7):
        self.use_text, self.use_numbers, self.pca_dim, self.C, self.seed = use_text, use_numbers, pca_dim, C, seed

    def _x(self, num, emb, fit=False):
        from sklearn.decomposition import PCA
        from sklearn.preprocessing import StandardScaler
        parts = []
        if self.use_numbers:
            if fit:
                self.scaler = StandardScaler().fit(num)
            parts.append(self.scaler.transform(num))
        if self.use_text:
            if fit:
                self.pca = PCA(n_components=min(self.pca_dim, emb.shape[0] - 1, emb.shape[1]),
                               random_state=self.seed).fit(emb)
                self.pca_scale = float(np.std(self.pca.transform(emb))) or 1.0
            parts.append(self.pca.transform(emb) / self.pca_scale)
        return np.hstack(parts)

    def fit(self, num, emb, y, w):
        from sklearn.linear_model import LogisticRegression
        y, w = np.asarray(y), np.asarray(w, dtype=float).copy()
        pos, neg = w[y == 1].sum(), w[y == 0].sum()
        if pos > 0:
            w[y == 1] *= (neg / 3.0) / pos          # positives weigh 1/3 of negatives in total
        self.clf = LogisticRegression(C=self.C, max_iter=5000)
        self.clf.fit(self._x(num, emb, fit=True), y, sample_weight=w / w.mean())
        return self

    def score(self, num, emb):
        return self.clf.predict_proba(self._x(num, emb))[:, 1]


def training_rows(windows_by_ep, emb_by_ep, labels, eps, names):
    """Keep only windows that have a label in windows.csv (dropped ones are not used for training)."""
    num, emb, y, w = [], [], [], []
    for ep in eps:
        for i, win in enumerate(windows_by_ep[ep]):
            lab = labels.get((ep, round(win["start"], 3)))
            if lab is None:
                continue
            num.append([float(win["features"][n]) for n in names])
            emb.append(emb_by_ep[ep][i])
            y.append(lab[0])
            w.append(lab[1])
    return (np.array(num, dtype=np.float32), np.array(emb, dtype=np.float32), np.array(y), np.array(w))


def auc(y, s):
    """Chance a random positive scores above a random negative (ties count half)."""
    y, s = np.asarray(y), np.asarray(s)
    p, n = s[y == 1], s[y == 0]
    if len(p) == 0 or len(n) == 0:
        return None
    return float(((p[:, None] > n[None, :]).sum() + 0.5 * (p[:, None] == n[None, :]).sum()) / (len(p) * len(n)))


def save(head, path, meta):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "wb") as f:
        pickle.dump({"head": head, "meta": meta}, f)
    with open(os.path.splitext(path)[0] + ".json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)


def load(path):
    with open(path, "rb") as f:
        d = pickle.load(f)
    return d["head"], d["meta"]
