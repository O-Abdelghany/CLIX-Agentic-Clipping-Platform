"""Option 4: a small LLM fine-tuned to answer "yes" or "no" for each window (the Rhapsody recipe,
arXiv 2505.19429, which fine-tuned Llama-3.2-1B to say whether a podcast segment is a highlight).

    prompt = instruction + the window's transcript + "Would a clipper cut a clip here? Answer:"
    training target = " yes" (clipped, label 1) or " no" (label 0); the loss is only on that one token
    score = P(yes) / (P(yes) + P(no)) at the answer position, a number from 0 to 1

Same windows, same labels and same weights as the classifier (option 1); only the model changes.

Fits an 8 GB GPU: the base model stays frozen (bf16) and LoRA adds small trainable matrices
(rank 16 on the attention projections, a few million weights). Short prompts (<= 512 tokens), batch 4.

Default base model (decided 2026-12-19): google/gemma-4-E2B-it. On the Egyptian part of Dialectal Arabic
MMLU (arXiv 2510.27543) small Gemma models did far better than small Qwen models (Gemma-3-4B 41.0 vs
Qwen3-4B 28.7, where 25 = guessing). Unsloth's guide says Gemma 4 E2B LoRA fits 8-10 GB, so the config uses
batch 2 x 8 accumulation steps (same effective batch of 16 as before, less memory). Gemma 4 checkpoints are
multimodal, so load_model falls back to the image-text class when the plain text class does not accept
them, and puts LoRA on whichever attention projections exist.
Other choices, one setting away (`ft_base_model`): Qwen/Qwen3-1.7B (the earlier default), Qwen/Qwen3.5-2B.
Llama-3.2-1B-Instruct is what Rhapsody used, but it does not list Arabic among its languages.

The training loop is plain torch (no Trainer), written against two small things a test can fake:
- tok.encode(text) -> list of token ids, tok.pad_id, tok.yes_id, tok.no_id
- model(input_ids=..., attention_mask=...).logits
"""
import math
import os
import random

PROMPT = ("Below is one minute of a podcast transcript (Egyptian Arabic mixed with English), one line per "
          "sentence as speaker: text. Would a human clipper choose this minute for a short standalone clip "
          "on TikTok, Reels or Shorts? Answer yes or no.\n\nTranscript:\n{text}\n\nAnswer:")


def prompt_ids(tok, text, max_len):
    """Prompt token ids; a long transcript is cut in the middle so the instruction and 'Answer:' stay."""
    ids = tok.encode(PROMPT.format(text=text.strip() or "(no speech)"))
    if len(ids) <= max_len:
        return ids
    head = tok.encode(PROMPT.split("{text}")[0])
    tail = tok.encode(PROMPT.split("{text}")[1])
    body = ids[len(head):len(ids) - len(tail)]
    keep = max_len - len(head) - len(tail)
    return head + body[:keep] + tail


def examples(windows_by_ep, labels, eps):
    """(text, label, weight) for every labelled window of these episodes (dropped windows are not used)."""
    out = []
    for ep in eps:
        for w in windows_by_ep[ep]:
            lab = labels.get((ep, round(w["start"], 3)))
            if lab is not None:
                out.append((w["text"], lab[0], lab[1]))
    return out


def balanced_weights(rows, neg_per_pos=3.0):
    """Positives weigh 1/neg_per_pos of the negatives in total (the plan's 1:3 balance, no data thrown away)."""
    pos = sum(w for _, y, w in rows if y == 1)
    neg = sum(w for _, y, w in rows if y == 0)
    k = (neg / neg_per_pos) / pos if pos else 1.0
    ws = [w * k if y == 1 else w for _, y, w in rows]
    mean = sum(ws) / len(ws) if ws else 1.0
    return [w / mean for w in ws]


def _batch(tok, id_lists, device):
    import torch
    n = max(len(x) for x in id_lists)
    ids = torch.full((len(id_lists), n), tok.pad_id, dtype=torch.long)
    mask = torch.zeros((len(id_lists), n), dtype=torch.long)
    for i, x in enumerate(id_lists):          # left padding: the answer position is always the last one
        ids[i, n - len(x):] = torch.tensor(x)
        mask[i, n - len(x):] = 1
    return ids.to(device), mask.to(device)


def yes_no_logits(model, tok, id_lists, device):
    """(batch, 2) logits for [no, yes] at the answer position."""
    ids, mask = _batch(tok, id_lists, device)
    logits = model(input_ids=ids, attention_mask=mask).logits[:, -1, :]
    return logits[:, [tok.no_id, tok.yes_id]].float()


def score_texts(model, tok, texts, max_len=512, batch_size=8, device="cpu"):
    """P(yes) / (P(yes) + P(no)) for each text."""
    import torch
    model.eval()
    out = []
    with torch.no_grad():
        for i in range(0, len(texts), batch_size):
            ids = [prompt_ids(tok, t, max_len) for t in texts[i:i + batch_size]]
            out += torch.softmax(yes_no_logits(model, tok, ids, device), dim=-1)[:, 1].tolist()
    return out


def train(model, tok, rows, *, epochs=2, lr=2e-4, batch_size=4, grad_accum=4, max_len=512, seed=7,
          device="cpu", val_rows=None, log=print):
    """Fine-tune on (text, label, weight) rows: weighted cross-entropy on the yes/no token only.
    With val_rows, keeps the epoch with the best validation AUC (early stopping). Returns a log."""
    import torch
    from scorer_compare.trained import auc
    rng = random.Random(seed)
    torch.manual_seed(seed)
    ws = balanced_weights(rows)
    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=lr)
    steps = math.ceil(len(rows) / batch_size) * epochs // grad_accum or 1
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: max(0.0, 1 - s / steps))
    history, best = [], None
    order = list(range(len(rows)))
    for ep in range(epochs):
        model.train()
        rng.shuffle(order)
        total, n = 0.0, 0
        for b, i in enumerate(range(0, len(order), batch_size)):
            idx = order[i:i + batch_size]
            ids = [prompt_ids(tok, rows[j][0], max_len) for j in idx]
            y = torch.tensor([rows[j][1] for j in idx], device=device)
            w = torch.tensor([ws[j] for j in idx], device=device, dtype=torch.float)
            loss = (torch.nn.functional.cross_entropy(yes_no_logits(model, tok, ids, device), y,
                                                      reduction="none") * w).mean()
            (loss / grad_accum).backward()
            total, n = total + loss.item() * len(idx), n + len(idx)
            if (b + 1) % grad_accum == 0 or i + batch_size >= len(order):
                torch.nn.utils.clip_grad_norm_(params, 1.0)
                opt.step()
                sched.step()
                opt.zero_grad()
        rec = {"epoch": ep + 1, "train_loss": total / max(n, 1)}
        if val_rows:
            rec["val_auc"] = auc([y for _, y, _ in val_rows],
                                 score_texts(model, tok, [t for t, _, _ in val_rows], max_len, device=device))
            if best is None or (rec["val_auc"] or 0) > best[0]:
                best = (rec["val_auc"] or 0, {k: p.detach().clone() for k, p in model.named_parameters()
                                              if p.requires_grad})
        history.append(rec)
        log(f"  epoch {ep + 1}: {rec}")
    if best is not None:                       # put back the trainable weights of the best epoch
        with torch.no_grad():
            for k, p in model.named_parameters():
                if k in best[1]:
                    p.copy_(best[1][k])
    return history


# ---------------- the real model (Hugging Face + LoRA); not used by the offline tests ----------------

class HFTok:
    """Wraps a Hugging Face tokenizer into the small interface above."""

    def __init__(self, hf):
        self.hf = hf
        self.pad_id = hf.pad_token_id if hf.pad_token_id is not None else hf.eos_token_id
        self.yes_id = self._one(" yes")
        self.no_id = self._one(" no")

    def _one(self, word):
        ids = self.hf.encode(word, add_special_tokens=False)
        return ids[0]                          # " yes" / " no" are single tokens in Qwen and Llama

    def encode(self, text):
        return self.hf.encode(text, add_special_tokens=False)


ATTENTION_PROJ = ("q_proj", "k_proj", "v_proj", "o_proj")


def _load_base(base, dtype):
    """Text-only class first (Qwen3, Llama); multimodal checkpoints (Qwen3.5, Gemma 4) need another class.
    Only text goes in either way (input_ids + attention_mask)."""
    import transformers
    tried = []
    for name in ("AutoModelForCausalLM", "AutoModelForImageTextToText", "AutoModelForMultimodalLM"):
        cls = getattr(transformers, name, None)
        if cls is None:
            continue
        try:
            return cls.from_pretrained(base, torch_dtype=dtype)
        except ValueError as exc:              # "Unrecognized configuration class ..." for this Auto class
            tried.append(f"{name}: {exc}")
    raise ValueError(f"could not load {base} with the installed transformers "
                     f"(update it: pip install -U transformers). Tried:\n" + "\n".join(tried))


def _attention_modules(model):
    """LoRA targets: the attention projections this model has (hybrid models have them in some layers only)."""
    present = {n.rsplit(".", 1)[-1] for n, _ in model.named_modules()}
    found = [m for m in ATTENTION_PROJ if m in present]
    return found or "all-linear"


def load_model(base, lora_r=16, lora_alpha=32, lora_dropout=0.05, adapter=None):
    """Frozen base in bf16 on the GPU + LoRA adapters (new ones, or saved ones from `adapter`)."""
    import torch
    from peft import LoraConfig, PeftModel, get_peft_model
    from transformers import AutoTokenizer
    device = "cuda" if torch.cuda.is_available() else "cpu"
    hf_tok = AutoTokenizer.from_pretrained(base)
    model = _load_base(base, torch.bfloat16 if device == "cuda" else torch.float32).to(device)
    model.config.use_cache = False
    if adapter:
        model = PeftModel.from_pretrained(model, adapter)
    else:
        model.gradient_checkpointing_enable()
        model.enable_input_require_grads()
        model = get_peft_model(model, LoraConfig(r=lora_r, lora_alpha=lora_alpha, lora_dropout=lora_dropout,
                                                 target_modules=_attention_modules(model),
                                                 task_type="CAUSAL_LM"))
    return model, HFTok(hf_tok), device


def save_adapter(model, path, meta):
    import json
    os.makedirs(path, exist_ok=True)
    model.save_pretrained(path)                 # only the LoRA weights (a few MB), not the base model
    with open(os.path.join(path, "clix_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
