"""Compare the four scorer options on the same held-out episodes.

Run from the CLIX Code folder (the trained steps need torch + sentence-transformers):

  python -m scorer_compare retrain --config scorer_compare/my_config.json
        ONE command when more data arrives: dataset_builder plan + build -> windows -> folds ->
        cross-validated trained scores -> final model on all episodes -> evaluation report.

  The steps on their own:
  python -m scorer_compare prepare   # window table, per-episode windows, folds
  python -m scorer_compare trained   # option 1: cross-validated scores + final model
  python -m scorer_compare finetuned # option 4: small LLM fine-tuned (LoRA) to answer yes/no
  python -m scorer_compare llm --mode zero      # option 3 (zero-shot)
  python -m scorer_compare llm --mode few       # option 2 (few-shot)
  python -m scorer_compare eval      # scorer_eval report for every scores file that exists

  Using a scorer on a NEW episode (no labels), for Stage 3 architecture 1:
  python -m scorer_compare score --episode data/episodes/<id> [--option trained]
        -> <episode>/stage3/scorer/<option>_scores.csv
"""
import argparse
import csv
import json
import os
import subprocess
import sys
import time

from scorer_compare import folds as folds_mod
from scorer_compare.stage1_windows import EpisodeStage1, windows as episode_windows

HERE = os.path.dirname(os.path.abspath(__file__))
OPTIONS = {"trained": "trained_scores.csv", "finetuned": "finetuned_scores.csv", "fewshot": "fewshot_scores.csv",
           "zeroshot": "zeroshot_scores.csv"}


def load_config(path=None):
    with open(os.path.join(HERE, "config.example.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    if path:
        with open(path, encoding="utf-8") as f:
            cfg.update(json.load(f))
    cfg.pop("_note", None)
    return cfg


def _p(cfg, *parts):
    return os.path.join(cfg["out"], *parts)


def _write_json(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def _read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ---------------- data ----------------

def build_table(cfg):
    """dataset_builder plan + build (the labelled window table)."""
    py = sys.executable
    plan = [py, "-m", "dataset_builder", "plan", "--config", cfg["builder_config"], "--out", _p(cfg, "plan")]
    if cfg.get("merged"):
        plan += ["--merged", cfg["merged"]] + (["--clips", cfg["merged_clips"]] if cfg.get("merged_clips") else [])
    for r in cfg.get("results") or []:
        plan += ["--results", r["file"], "--podcast", r["podcast"]]
        if r.get("engagement"):
            plan += ["--engagement", r["engagement"]]
    if cfg.get("results"):
        plan += ["--episodes", cfg["episodes"]]
    subprocess.run(plan, check=True)
    subprocess.run([py, "-m", "dataset_builder", "build", "--plan", _p(cfg, "plan", "plan.json"),
                    "--stage1", cfg["stage1_root"], "--replay", cfg["replay"], "--out", _p(cfg, "table")],
                   check=True)


def read_labels(path):
    """{(ep, start): (label, weight)} from windows.csv; pos count per episode."""
    labels, pos = {}, {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            labels[(r["ep"], round(float(r["start"]), 3))] = (int(r["label"]), float(r["weight"]))
            pos[r["ep"]] = pos.get(r["ep"], 0) + (r["label"] == "1")
    return labels, pos


def prepare(cfg):
    labels, pos = read_labels(_p(cfg, "table", "windows.csv"))
    eps = sorted(pos)
    for ep in eps:
        # always rebuilt (a second or two per episode), so a re-run Stage 1 is never read stale
        _write_json(_p(cfg, "windows", f"{ep}.json"), episode_windows(ep, os.path.join(cfg["stage1_root"], ep)))
    folds = folds_mod.make_folds(pos, cfg["k_folds"], cfg["n_val"], cfg["seed"])
    _write_json(_p(cfg, "folds.json"), folds)
    plan = _read_json(_p(cfg, "plan", "plan.json"))
    # scorer_eval reads "podcast/ep" -> split; in cross-validation every episode is a test episode once
    pod = {f"{s['ep']}": s["podcast"] for s in plan["sections"]}
    _write_json(_p(cfg, "eval_splits.json"), {f"{pod[e]}/{e}": "test" for e in eps})
    print(f"{len(eps)} episodes, {sum(pos.values())} positive windows, {len(folds)} folds:")
    for f in folds:
        print(f"  fold {f['fold']}: test {f['test']} ({sum(pos[e] for e in f['test'])} pos), val {f['val']}")
    return folds


def load_windows(cfg, eps):
    return {ep: _read_json(_p(cfg, "windows", f"{ep}.json")) for ep in eps}


def write_scores(path, rows):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ep", "start", "end", "score"])
        for ep, start, end, s in rows:
            w.writerow([ep, f"{start:g}", f"{end:g}", f"{s:.6f}"])


# ---------------- option 1: trained ----------------

def run_trained(cfg, variants=(("trained", True, True), ("trained_numbers_only", False, True),
                               ("trained_text_only", True, False))):
    import numpy as np
    from scorer_compare import trained as T
    labels, _ = read_labels(_p(cfg, "table", "windows.csv"))
    folds = _read_json(_p(cfg, "folds.json"))
    eps = sorted({e for f in folds for e in f["test"]})
    wins = load_windows(cfg, eps)
    emb = T.embed_windows(wins, cfg["backbone"], _p(cfg, "cache", "emb"))
    names = T.feature_names(wins)
    report = {}
    for name, use_text, use_numbers in variants:
        rows, fold_log = [], []
        for f in folds:
            tr = T.training_rows(wins, emb, labels, f["train"], names)
            va = T.training_rows(wins, emb, labels, f["val"], names)
            best = None
            for C in cfg["C_grid"]:
                h = T.Head(use_text, use_numbers, cfg["pca_dim"], C, cfg["seed"]).fit(*tr)
                a = T.auc(va[2], h.score(va[0], va[1]))
                if a is not None and (best is None or a > best[0]):
                    best = (a, C)
            C = best[1] if best else cfg["C_grid"][len(cfg["C_grid"]) // 2]
            both = [np.concatenate([a, b]) for a, b in zip(tr, va)]       # refit on train + val
            h = T.Head(use_text, use_numbers, cfg["pca_dim"], C, cfg["seed"]).fit(*both)
            for ep in f["test"]:
                s = h.score(T.numbers(wins[ep], names), emb[ep])
                rows += [(ep, w["start"], w["end"], float(v)) for w, v in zip(wins[ep], s)]
            fold_log.append({"fold": f["fold"], "C": C, "val_auc": best[0] if best else None})
        write_scores(_p(cfg, f"{name}_scores.csv"), rows)
        report[name] = fold_log
        print(name, fold_log)
    # final model for production: all episodes, C = most chosen across folds
    Cs = [x["C"] for x in report["trained"]]
    C = max(set(Cs), key=Cs.count)
    allrows = T.training_rows(wins, emb, labels, eps, names)
    head = T.Head(True, True, cfg["pca_dim"], C, cfg["seed"]).fit(*allrows)
    T.save(head, _p(cfg, "model", "scorer_trained.pkl"),
           {"backbone": cfg["backbone"], "features": names, "C": C, "pca_dim": cfg["pca_dim"],
            "episodes": eps, "n_windows": int(len(allrows[2])), "n_pos": int(allrows[2].sum())})
    _write_json(_p(cfg, "trained_folds.json"), report)
    print("final model ->", _p(cfg, "model", "scorer_trained.pkl"))


# ---------------- option 4: small fine-tuned LLM ----------------

def run_finetuned(cfg, backend=None, log=print):
    """Cross-validated yes/no fine-tuning (one LoRA per fold), then a final LoRA on all episodes.
    backend(adapter=None) -> (model, tok, device) can be replaced (the tests pass a tiny fake model)."""
    from scorer_compare import finetuned_llm as F
    backend = backend or (lambda adapter=None: F.load_model(cfg["ft_base_model"], cfg["ft_lora_r"],
                                                            cfg["ft_lora_alpha"], adapter=adapter))
    save = cfg.get("ft_save", F.save_adapter)
    labels, _ = read_labels(_p(cfg, "table", "windows.csv"))
    folds = _read_json(_p(cfg, "folds.json"))
    eps = sorted({e for f in folds for e in f["test"]})
    wins = load_windows(cfg, eps)
    kw = dict(epochs=cfg["ft_epochs"], lr=cfg["ft_lr"], batch_size=cfg["ft_batch_size"],
              grad_accum=cfg["ft_grad_accum"], max_len=cfg["ft_max_len"], seed=cfg["seed"], log=log)
    rows, report = [], []
    for f in folds:
        log(f"finetuned fold {f['fold']}: train {len(f['train'])} episodes, val {f['val']}")
        model, tok, device = backend()
        hist = F.train(model, tok, F.examples(wins, labels, f["train"]), device=device,
                       val_rows=F.examples(wins, labels, f["val"]), **kw)
        for ep in f["test"]:
            s = F.score_texts(model, tok, [w["text"] for w in wins[ep]], cfg["ft_max_len"], device=device)
            rows += [(ep, w["start"], w["end"], float(v)) for w, v in zip(wins[ep], s)]
        best = max(hist, key=lambda r: r.get("val_auc") or 0)
        report.append({"fold": f["fold"], "history": hist, "best_epoch": best["epoch"]})
        del model
    write_scores(_p(cfg, "finetuned_scores.csv"), rows)
    _write_json(_p(cfg, "finetuned_folds.json"), report)
    # final adapter for production: all episodes, epochs = most chosen best epoch across folds
    picks = [r["best_epoch"] for r in report]
    model, tok, device = backend()
    F.train(model, tok, F.examples(wins, labels, eps), device=device,
            **{**kw, "epochs": max(set(picks), key=picks.count)})
    out = _p(cfg, "model", "scorer_finetuned_lora")
    save(model, out, {"base_model": cfg["ft_base_model"], "episodes": eps, "epochs": max(set(picks), key=picks.count),
                      "prompt": F.PROMPT})
    log(f"final adapter -> {out}")


# ---------------- options 2 and 3: LLM ----------------

def run_llm(cfg, mode, only=None):
    from app import llm
    from scorer_compare import llm_scorer as L
    os.environ["CLIX_LLM_FALLBACK"] = "none"    # one option = one model; resume later instead of mixing
    labels, _ = read_labels(_p(cfg, "table", "windows.csv"))
    folds = _read_json(_p(cfg, "folds.json"))
    eps = sorted({e for f in folds for e in f["test"]})
    if only:
        eps = [e for e in eps if e in only]
    all_eps = sorted({e for f in folds for e in f["test"]})
    wins = load_windows(cfg, all_eps)
    name = "zeroshot" if mode == "zero" else "fewshot"
    cache = _p(cfg, "cache", name)
    log_rows = []
    for ep in eps:
        fold = next(f for f in folds if ep in f["test"])
        examples = None
        if mode == "few":
            examples = L.pick_examples(wins, labels, fold["train"] + fold["val"], cfg["fewshot_pos"],
                                       cfg["fewshot_neg"], cfg["seed"] + fold["fold"])
        s1 = EpisodeStage1(os.path.join(cfg["stage1_root"], ep))
        ep_cache = os.path.join(cache, f"fold{fold['fold']}") if mode == "few" else cache
        for attempt in range(cfg.get("llm_overload_retries", 40)):
            try:
                scores, missing, failed = L.score_episode(ep, s1, wins[ep], ep_cache, cfg["llm_block_s"],
                                                          cfg["llm_context_s"], examples)
                break
            except llm.LLMRateLimitError as err:
                if "daily" in str(err):
                    raise                    # quota used up: stop; the cache keeps finished blocks
                # free-tier model overloaded (HTTP 503/429): wait and continue from the cache
                print(f"  {ep}: {str(err)[:120]}; waiting {cfg.get('llm_overload_wait_s', 120)} s", flush=True)
                time.sleep(cfg.get("llm_overload_wait_s", 120))
        else:
            raise SystemExit(f"{name}: model still overloaded after many waits; run again later (resumes)")
        print(f"{name} {ep}: {len(scores)}/{len(wins[ep])} windows scored, {missing} skipped by the model, "
              f"{failed} blocks failed", flush=True)
        log_rows.append({"ep": ep, "scored": len(scores), "windows": len(wins[ep]), "missing": missing,
                         "failed_blocks": failed})
    # write the file from the cache for every episode done so far
    rows, done = [], []
    for ep in all_eps:
        fold = next(f for f in folds if ep in f["test"])
        d = os.path.join(cache, f"fold{fold['fold']}", ep) if mode == "few" else os.path.join(cache, ep)
        if not os.path.isdir(d):
            continue
        got = {}
        models = set()
        for fn in os.listdir(d):
            c = _read_json(os.path.join(d, fn))
            got.update({int(k): v for k, v in c["scores"].items()})
            models.add(c.get("model"))
        if len(got) < len(wins[ep]):
            continue                         # unfinished episode: left out until complete
        done.append({"ep": ep, "models": sorted(m for m in models if m)})
        rows += [(ep, w["start"], w["end"], got[i]) for i, w in enumerate(wins[ep])]
    write_scores(_p(cfg, f"{name}_scores.csv"), rows)
    _write_json(_p(cfg, f"{name}_log.json"), {"episodes_complete": done, "this_run": log_rows})
    print(f"{name}: {len(done)}/{len(all_eps)} episodes complete -> {_p(cfg, name + '_scores.csv')}")


# ---------------- evaluation ----------------

def run_eval(cfg, out_name="eval"):
    from scorer_eval.cli import run
    from scorer_eval.config import load_config as eval_config
    scorers = {}
    for fn in sorted(os.listdir(cfg["out"])):
        if fn.endswith("_scores.csv"):
            scorers[fn[: -len("_scores.csv")]] = _p(cfg, fn)
    run(scorers, _p(cfg, "plan", "plan.json"), _p(cfg, out_name), cfg["replay"],
        _p(cfg, "table", "windows.csv"), "test", _p(cfg, "eval_splits.json"), eval_config(None))
    print("report ->", _p(cfg, out_name, "report.md"))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="scorer_compare", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["retrain", "table", "prepare", "trained", "finetuned", "llm", "eval", "score"])
    ap.add_argument("--episode", help="score: the new episode's folder (with stage1/)")
    ap.add_argument("--option", default="trained", help="score: trained, finetuned, fewshot or zeroshot")
    ap.add_argument("--config")
    ap.add_argument("--mode", choices=["zero", "few"])
    ap.add_argument("--episodes", nargs="*", help="llm: only these episodes (for a quick try)")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    if a.cmd == "score":
        from scorer_compare.score_new import score_new_episode
        if not a.episode:
            ap.error("score needs --episode")
        print("scores ->", score_new_episode(a.episode, a.option, cfg))
        return
    if a.cmd in ("retrain", "table"):
        build_table(cfg)
    if a.cmd in ("retrain", "prepare"):
        prepare(cfg)
    if a.cmd in ("retrain", "trained"):
        run_trained(cfg)
    if a.cmd == "finetuned" or (a.cmd == "retrain" and cfg.get("retrain_finetuned")):
        run_finetuned(cfg)
    if a.cmd == "llm":
        if not a.mode:
            ap.error("llm needs --mode zero or --mode few")
        run_llm(cfg, a.mode, a.episodes)
    if a.cmd in ("retrain", "eval"):
        run_eval(cfg)
