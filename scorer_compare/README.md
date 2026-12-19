# scorer_compare

Compares the four candidate-finder options from the team plan (`docs/CLIX_TEAM_CONTEXT.md`, Stage 3 design),
all fed **only Stage 1 output**, all scored on the **same held-out episodes** with `scorer_eval/`, random as the floor:

| option | what it is |
|---|---|
| `trained` | frozen pretrained text encoder (`Qwen/Qwen3-Embedding-0.6B`; `BAAI/bge-m3` before Dec 2026, a setting) + Stage 1 numbers -> small logistic-regression head trained on clipper labels |
| `finetuned` | small LLM (`google/gemma-4-E2B-it`, a setting; `Qwen/Qwen3-1.7B` before Dec 2026) fine-tuned with LoRA to answer "yes"/"no" per window; score = P(yes). The Rhapsody recipe (arXiv 2505.19429), same windows and labels as `trained`, fits 8 GB |
| `fewshot` | prompted LLM (the `app/llm.py` "scorer" model: by default `gemma4:e4b` on the laptop through Ollama; `CLIX_SCORER_OLLAMA_MODEL` to change) with 3 clipped + 3 not-clipped example windows from **training episodes only** |
| `zeroshot` | the same LLM and prompt, no examples |

Extra rows in the report (`trained_numbers_only`, `trained_text_only`) show what each half of the trained model adds.

## One command when more data arrives

```
.venv-scorer\Scripts\python -m scorer_compare retrain --config scorer_compare\my_config.json
```

= dataset_builder `plan` + `build` (window table) -> per-episode windows -> folds -> cross-validated trained scores ->
final models on all episodes (`runs/scorer/model/scorer_trained.pkl`, `scorer_finetuned_lora/`; set `retrain_finetuned: false` to skip the slower LoRA step) -> `runs/scorer/eval/report.md`.
New podcasts: add them to `results` (or point `merged` at `merged/moments.json`) and put their Stage 1 folders in
`stage1_root/<episode_id>/stage1/`. The LLM options are run separately (`llm --mode zero|few`) because they use the
free API quota; finished blocks are cached, so a stopped run resumes.

## How the test works

**4-fold cross-validation by episode.** Every episode is the test episode exactly once; for its fold, the trained
head learns from the other episodes (2 of them used as validation to pick the regularisation `C`), and the
few-shot examples come only from those other episodes. All options are then evaluated on all episodes at once.
Why not one fixed test split: with 16 episodes that is 2-3 test episodes, too few to trust.

Windows: 60 s every 15 s (same grid as dataset_builder). Training uses only labelled windows (dropped partial /
replay-peak windows are not used); scoring covers every window of the test episode.

## Steps on their own

```
python -m scorer_compare table      # dataset_builder plan + build
python -m scorer_compare prepare    # windows/<ep>.json, folds.json, eval_splits.json
python -m scorer_compare trained    # needs torch + sentence-transformers (.venv-scorer)
python -m scorer_compare finetuned  # needs torch + transformers + peft (.venv-scorer); one LoRA per fold + a final one
python -m scorer_compare llm --mode zero
python -m scorer_compare llm --mode few
python -m scorer_compare eval       # every *_scores.csv in runs/scorer -> eval/report.md
```

`.venv-scorer` = a venv that reuses the team venv's CUDA torch (via a `.pth` file) and adds `transformers`,
`sentence-transformers` and `peft`, so the team venv used by Stage 1 is not changed.

## Tests

`python -m unittest discover -s scorer_compare/tests -t .` (fake Stage 1, fake model calls, offline).
