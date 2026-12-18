"""librosa's Viterbi decoding, run on the GPU for many audio pieces at once.

pYIN spends ~87% of its time in Viterbi (one step per 20 ms frame, 706 pitch states). On the
CPU that is ~7 min for a 2 h podcast and more cores barely help (memory-bound). On the GPU
all 1-minute pieces are decoded together, so a 2 h podcast needs only ~3,000 steps.

Same maths as librosa.sequence.viterbi: float64, same epsilon, first index wins on ties.
Used by app.preprocessing.pitch only when PyTorch can see a CUDA GPU.
"""

import numpy as np


def available():
    try:
        import torch
        return torch.cuda.is_available()
    except ImportError:
        return False


def viterbi(prob, transition, *, p_init=None, return_logp=False):
    """Drop-in for librosa.sequence.viterbi(prob[..., m, T], transition[m, m], p_init=...)."""
    import torch
    from librosa.util import tiny
    prob = np.asarray(prob)
    *prefix, m, steps = prob.shape
    if p_init is None:
        p_init = np.full(m, 1.0 / m)
    eps = tiny(prob)
    dev = torch.device("cuda")
    log_trans = torch.from_numpy(np.log(transition + eps)).to(dev, torch.float64)       # [k, j]
    log_prob = torch.from_numpy(np.log(prob.reshape(-1, m, steps) + eps)).to(dev, torch.float64)
    batch = log_prob.shape[0]
    value = log_prob[:, :, 0] + torch.from_numpy(np.log(p_init + eps)).to(dev, torch.float64)
    ptr = torch.zeros((steps, batch, m), dtype=torch.int16, device=dev)
    for t in range(1, steps):
        best, idx = torch.max(value[:, :, None] + log_trans[None], dim=1)   # over previous state k
        ptr[t] = idx.to(torch.int16)
        value = log_prob[:, :, t] + best
    last = torch.argmax(value, dim=1)
    logp = value.gather(1, last[:, None])[:, 0].cpu().numpy()
    ptr = ptr.cpu().numpy().astype(np.int64)
    states = np.empty((batch, steps), dtype=np.uint16)
    state = last.cpu().numpy()
    rows = np.arange(batch)
    states[:, -1] = state
    for t in range(steps - 1, 0, -1):
        state = ptr[t, rows, state]
        states[:, t - 1] = state
    states = states.reshape(*prefix, steps)
    if return_logp:
        return states, logp.reshape(prefix)
    return states
