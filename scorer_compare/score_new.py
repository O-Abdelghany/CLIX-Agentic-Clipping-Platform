"""Score a NEW episode (no labels) with one scorer option, so architecture 1 runs on any episode.

    python -m scorer_compare score --episode data/episodes/<id> [--option trained] [--config ...]

The comparison commands only score labelled episodes (cross-validation). This one scores every
60 s window (every 15 s) of one new episode, using what the comparison left behind:
  trained    the final head saved by `retrain` / `trained`  (<out>/model/scorer_trained.pkl)
  finetuned  the final LoRA adapter saved by `finetuned`      (<out>/model/scorer_finetuned_lora)
  fewshot    the LLM with examples from ALL labelled episodes  (<out>/table, <out>/windows)
  zeroshot   the LLM alone (needs nothing from training)
and writes <episode>/stage3/scorer/<option>_scores.csv (ep,start,end,score), the file Stage 3 reads.
The episode id is the one in stage1/episode.json (or the folder name), as Stage 3 reads it.
"""
import csv
import json
import os

from app.closed import ensure_open
from scorer_compare.stage1_windows import EpisodeStage1, windows

OPTIONS = ("trained", "finetuned", "fewshot", "zeroshot")


def episode_id(folder):
    return EpisodeStage1(folder).episode.get("episode_id") or os.path.basename(os.path.normpath(folder))


def _model_path(cfg, *parts):
    return os.path.join(cfg["out"], "model", *parts)


def _trained(cfg, ep, wins, work):
    from scorer_compare import trained as T
    path = _model_path(cfg, "scorer_trained.pkl")
    if not os.path.exists(path):
        raise SystemExit(f"no saved trained scorer at {path}; run `python -m scorer_compare retrain` first")
    head, meta = T.load(path)
    names = T.feature_names({ep: wins})
    if list(meta.get("features") or []) != names:
        raise SystemExit("the saved trained scorer was made with different window numbers; retrain it")
    emb = T.embed_windows({ep: wins}, meta.get("backbone") or cfg["backbone"],
                          os.path.join(work, "cache", "emb"))
    return [float(s) for s in head.score(T.numbers(wins, names), emb[ep])]


def _finetuned(cfg, ep, wins, work):
    from scorer_compare import finetuned_llm as F
    path = _model_path(cfg, "scorer_finetuned_lora")
    if not os.path.isdir(path):
        raise SystemExit(f"no saved fine-tuned adapter at {path}; run `python -m scorer_compare finetuned` first")
    with open(os.path.join(path, "clix_meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    model, tok, device = F.load_model(meta["base_model"], adapter=path)
    return [float(s) for s in F.score_texts(model, tok, [w["text"] for w in wins],
                                            cfg.get("ft_max_len", 512), device=device)]


def _llm(cfg, ep, wins, work, folder, examples, llm_call):
    from scorer_compare import llm_scorer as L
    name = "fewshot" if examples else "zeroshot"
    scores, _, failed = L.score_episode(ep, EpisodeStage1(folder), wins,
                                        os.path.join(work, "cache", name), cfg["llm_block_s"],
                                        cfg["llm_context_s"], examples, call=llm_call)
    if failed or len(scores) < len(wins):
        raise SystemExit(f"{name}: {failed} blocks failed; run again (finished blocks are cached)")
    return [scores[i] for i in range(len(wins))]


def _fewshot_examples(cfg):
    from scorer_compare import llm_scorer as L
    from scorer_compare.cli import load_windows, read_labels
    table = os.path.join(cfg["out"], "table", "windows.csv")
    if not os.path.exists(table):
        raise SystemExit(f"no labelled window table at {table}; run `python -m scorer_compare retrain` first")
    labels, pos = read_labels(table)
    eps = sorted(pos)
    return L.pick_examples(load_windows(cfg, eps), labels, eps, cfg.get("fewshot_pos", 3),
                           cfg.get("fewshot_neg", 3), cfg.get("seed", 7))


def score_new_episode(folder, option, cfg, llm_call=None):
    """Returns the path of the scores CSV written into the episode folder."""
    if option not in OPTIONS:
        raise SystemExit(f"unknown option {option!r}; use one of {OPTIONS}")
    ensure_open(folder, "scorer")
    ep = episode_id(folder)
    wins = windows(ep, folder)
    if not wins:
        raise SystemExit(f"no 60 s windows in {folder} (episode shorter than a minute, or no Stage 1)")
    work = os.path.join(folder, "stage3", "scorer")
    if option == "trained":
        scores = _trained(cfg, ep, wins, work)
    elif option == "finetuned":
        scores = _finetuned(cfg, ep, wins, work)
    else:
        examples = _fewshot_examples(cfg) if option == "fewshot" else None
        scores = _llm(cfg, ep, wins, work, folder, examples, llm_call)
    path = os.path.join(work, f"{option}_scores.csv")
    os.makedirs(work, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ep", "start", "end", "score"])
        for win, s in zip(wins, scores):
            w.writerow([ep, f"{win['start']:g}", f"{win['end']:g}", f"{s:.6f}"])
    return path
