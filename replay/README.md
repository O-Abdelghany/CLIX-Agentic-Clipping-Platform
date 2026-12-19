# YouTube "Most replayed" data

`fetch_heatmaps.py` saves the "Most replayed" curve (heatmap) for each episode.

- Reads cached yt-dlp `<id>.info.json` files first (the collection runs already saved them), so most episodes need no network request. Otherwise it asks yt-dlp for metadata only, with an 8 s pause between videos. `--refresh` forces a new request.
- Output: `heatmaps/<id>.json` (video id, title, duration, `available`, 100 bins of `start`, `end`, `value` 0–1) and `heatmaps/summary.json` (one line per episode, including errors).
- YouTube facts: always 100 bins (bin = duration / 100); the first bin is often high only because of the intro; low-view videos have no heatmap.

```powershell
python replay/fetch_heatmaps.py --ids data_collection/full/ep_ids_kamel.txt --podcast kamel
```

For a teammate's episodes: `--ids their_ids.txt --cache-dir path/to/their/cache` (searched recursively).

Results on 2026-12-17: Ma3 Kamel E7tiaty 22/22, Waie 25/25, Podcast 360 8/10 (one has no heatmap, one is members-only).
Test: `python -m unittest tests.test_replay_heatmaps`
