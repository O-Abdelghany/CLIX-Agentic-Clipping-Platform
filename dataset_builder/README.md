# dataset_builder

Turns matched clips + Stage 1 output into a labelled window table for the CLIX clip scorer.
Standalone, Python stdlib only. Reads `data_collection/` and `replay/` but never writes there.

## Two steps

```
moments (results_*.json or merged/moments.json)
   └─ plan ─> plan.json, sections.csv, splits.json      (what to download + run Stage 1 on)
                 └─ (you download those sections and run Stage 1 on each)
                       └─ build ─> windows.csv, dropped.csv, summary.md
```

Run from the `CLIX Code` folder:

```
python -m dataset_builder plan --results data_collection/results_kamel.json --podcast kamel ^
    --episodes data_collection/full/episodes.json ^
    --engagement data_collection/results_kamel_engagement.json --out dataset/plan

python -m dataset_builder build --plan dataset/plan/plan.json --stage1 dataset/stage1 ^
    --replay replay/heatmaps --out dataset/table
```

For the merged teammate files use `plan --merged merged/moments.json --clips merged/all_clips.json`.
To try it before real Stage 1 exists: `python -m dataset_builder fake-stage1 --plan dataset/plan/plan.json --out dataset/stage1_fake`.

## Rules (numbers in config.example.json, all first guesses)

- **Windows:** 60 s, every 15 s, on one grid per episode (start = multiple of 15 s, episode clock).
- **Positive (1):** overlap ≥ 0.8 × min(60 s, clip length). Long clip: window mostly inside it. Short clip: window holds most of it.
- **Negative (0):** touches no clip. `neg_kind` = `nearby` (inside a clip section) or `random`.
- **Dropped:** partial overlap; or a negative with ≥ 15 s on a "most replayed" peak (bin value ≥ 0.6). See `dropped.csv`.
- **Weight (positives):** 1 + 0.25 per extra distinct uploader (max 2), × 0.5 if the best upload got < 0.2× its account's median views, × 1.25 if ≥ 2×. Negatives = 1. All 0s are kept; the 1:3 balance is done at training time.
- **Split:** by episode, per podcast (≈70/15/15, at least 1 val + 1 test when a podcast has ≥ 3 episodes). Pass `--previous-splits old/splits.json` to keep old episodes where they were.
- **Whole episodes (default, `"stage1_scope": "whole"`):** Stage 1 runs on every full episode. `sections.csv` then has one row per episode, and the Stage 1 folder is named by episode id: `<root>/<episode_id>/stage1/`. Why: the model must learn to reject the ordinary parts it meets at run time, training matches production, and it's one simple rule.
- **Fallback `"stage1_scope": "mixed"`** (only if Stage 1 time is too slow): whole episode when the clip sections would cover ≥ 70% of it, otherwise the sections below plus random sections.
- **Nearby vs random negative:** nearby = within 450 s of a clip; random = farther.
- **Mixed sections:** 15 min centred on each clip, merged when close; random 5 min sections elsewhere (≥ 2 min from clip sections) with about as much time as the nearby negatives.

## Stage 1 layout expected by `build`

`<stage1 root>/<section_id>/stage1/{episode,transcript,speakers,voice,events}.json` (the normal Stage 1 format).
Times are on the **section clock** (0 = section start), because Stage 1 runs on the cut audio. If Stage 1 ran on the
whole episode instead, set `"stage1_clock": "episode"`.

## Columns of windows.csv

`start/end` episode seconds; `sec_start/sec_end` seconds inside the section's Stage 1 files; `label`, `neg_kind`, `weight`,
`cover` (how well the window covers its clip), `moment_id`, `n_uploaders`, `rel_views`, `replay_max` (highest replay bin
under the window, kept for analysis only), and simple Stage 1 checks: `n_sentences`, `n_words`, `speech_s`, `n_laughs`.
No model features yet: that is the model step.

## Tests

`python -m unittest discover -s dataset_builder/tests -t .` (19 tests; the Ma3 Kamel test runs only if `data_collection/results_kamel.json` exists).
