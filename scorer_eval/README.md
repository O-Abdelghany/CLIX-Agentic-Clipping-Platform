# scorer_eval

Measures how good a clip scorer is on **held-out episodes** (the `test` split from `dataset_builder`).
It does not care which model made the scores, so it works for version A, B, C or anything else.
Standalone, Python stdlib only (it reuses `dataset_builder.inputs.load_replay`). Numbers only: no human rating, no AI judge.

## Run

From the `CLIX Code` folder:

```
python -m scorer_eval --scores C=runs/scorer_c/test_scores.csv --plan dataset/plan/plan.json ^
    --replay replay/heatmaps --windows dataset/table/windows.csv --out eval/run1
```

- Several versions in one report: `--scores A=a.csv --scores B=b.csv --scores C=c.csv`
- Another split: `--split val` (use `val` while tuning, `test` only for the final number)
- Output in `--out`: `report.md` (the table), `metrics.json` (everything), `per_episode.csv` (one row per episode)

## Input: the scores file

One row per window the scorer looked at:

```
ep,start,end,score
abc123XYZ,0,60,0.12
abc123XYZ,15,75,0.31
```

`ep` = YouTube video id (`episode` or `video_id` also work), times in episode seconds, higher score = better clip.
The windows don't have to be on the 15 s grid. For versions A/B, which give a short list of candidates instead of
scores for every window, give every window the score of the best candidate that covers it (0 if none).

## How the picks are made

The scorer gives a score to every 60 s window, and windows overlap by 45 s. If we just took the 5 highest
windows, we'd usually get the same moment 5 times, shifted by 15 s. So we take the best window, then the best one
that doesn't overlap it, and so on (`nms_max_overlap_s`, default 0 s of overlap allowed). "Top k" below always means
these separate picks.

## The metrics, one at a time

Running example: a 90-minute episode, the model's top 5 picks are at minutes 12, 40, 41.5, 63 and 80.

**Replay side** (YouTube "most replayed" graph, 100 bins). Each window gets a replay value = the average height of the
graph under it. The top 20 % of windows in that episode (`replay_peak_top_frac`) count as "replay peaks".
The first bin is ignored by default because it is always high (people land at the start).

1. **replay_hit@1**: is the model's #1 pick a replay peak? Yes = 1, no = 0. Averaged over episodes, it is
   "in how many episodes did the very best pick land on a moment people rewatched".
2. **replay_precision@k**: of the top k picks, what share are replay peaks. If picks at minute 40 and 63 are peaks,
   precision@5 = 2/5 = 0.4.
3. **spearman** (rank correlation): forget the top picks and look at *all* windows. Sort them once by the model's
   score and once by the replay graph. If the two orders match, it's 1; no relation, 0; opposite, -1. It's the
   Pearson correlation of the ranks.
4. **kendall** (another rank correlation): take every pair of windows and ask "does the model put them in the same
   order as the replay graph?". Kendall = (pairs in the same order - pairs in the opposite order) / all pairs.
   Spearman and Kendall usually agree; Otani et al. (CVPR 2019) recommend reporting both for video highlights.

**Clipper side** (the clipper moments in `plan.json`, from episodes the model never trained on). A pick "hits" a moment
if it covers it by at least 50 % (`clip_hit_min_cover`, same cover rule as `dataset_builder`).

5. **clip_hit@1**: does the #1 pick hit a moment some clipper actually cut?
6. **clip_precision@k**: share of the top k picks that hit a clipper moment.
7. **clip_recall@k**: share of the episode's clipper moments found by the top k. Episode with 4 clipped moments,
   top 5 picks hit 2 of them: recall@5 = 0.5.
8. **label_auc** (needs `--windows`): take one window labelled 1 and one labelled 0 in `windows.csv`. AUC is the
   chance that the model scores the 1 higher. 0.5 = coin flip, 1.0 = always right. Dropped windows are not used.

Every metric is computed per episode and then averaged with equal weight per episode, so one long episode can't
dominate.

**Clipper precision is a strict test.** Clippers only cut some of the good moments, so a good pick nobody clipped
counts as a miss. That's why the random baseline matters more than the raw number.

## The random baseline

The same metrics are computed again with random scores, 1000 times (`random_trials`, seeded). The report shows:

- **random**: the average random result. It is the bar to beat. It is not always the obvious number: with ties in
  the replay graph more than 20 % of windows can be peaks, and short episodes have fewer possible picks.
- **random >= model**: in what share of the 1000 random runs random did at least as well as the model.
  5 % or less means the model's result is very unlikely to be luck. 40 % means random does that well often.

Kendall's random mean is 0 by symmetry and is not simulated (it's slow), so "random >= model" is empty for it.

## Settings (`config.example.json`, first guesses)

`k` list of k values · `nms_max_overlap_s` · `replay_peak_top_frac` · `ignore_first_replay_bin` ·
`clip_hit_min_cover` · `random_trials` · `seed`. Use `--config my.json` with only the keys you change.

## Limits to keep in mind

- Replay bins are coarse (about 50–70 s each for a 90-min episode), about the size of one window.
- With fewer than 5 test episodes the report warns that it is a smoke test, not a result.
- Episodes without replay data are skipped for replay metrics only (the report lists them).

## Tests

`python -m unittest discover -s scorer_eval/tests -t .` (12 tests, fake scores: a perfect scorer, an inverted one,
a random one, the intro-bin rule, and one end-to-end run of the command).
