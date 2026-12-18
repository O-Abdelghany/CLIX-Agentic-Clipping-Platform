# Output format (so everyone's results can be merged)

Each person sends one file per podcast: `output/share/<person>__<podcast>.json`. ammar runs:

```
python merge.py <folder with all received files> merged
```

This writes `merged/all_clips.json`, `merged/moments.json`, `merged/moments.csv` and `merged/summary.md`. The summary lists counts per podcast and warnings, such as a missing spot-check or different matching settings.

## The share file (`schema: "clix-clips/1"`)

| Key | What it holds |
|---|---|
| `schema`, `kit_version` | Format and kit version. merge.py refuses files without the schema. |
| `person`, `created` | Who collected it and when (UTC). |
| `podcast` | `slug`, `name`, `channel_url`, `show_names`, `hosts`. |
| `settings` | Matching thresholds actually used. merge.py warns if they differ between people. |
| `episodes` | Episodes used: `id` (YouTube id), `title`, `views`, `duration`, `kind` (`top`/`normal`/`manual`). |
| `accounts` | The accounts that were searched, with their `source`. |
| `clips` | **Every candidate**, including dropped ones (see below). |
| `moments` | Distinct moments after dedupe: the **labels**. |
| `spotcheck` | The 10 checked rows. |
| `engagement` | Per clip: views, likes, comments, upload_date, followers, `views_per_day`, `like_rate`, `rel_views` (views ÷ median views of that account's clips; null if the account has < 5 clips). From `kit/engagement.py`. |

### One clip

| Key | Meaning |
|---|---|
| `url` | Canonical link (YouTube `watch?v=` form, TikTok without query, Instagram `/reel/<id>/`) |
| `platform` | `youtube`, `tiktok`, `instagram` |
| `source` | `official`, `host`, `fan`, `multi`, `search`, `manual` |
| `account`, `account_id`, `account_name`, `followers` | Who posted it. `followers` is null when the site doesn't show it. |
| `title`, `description`, `duration`, `upload_date` (YYYYMMDD) | |
| `views`, `likes`, `comments`, `reposts`, `saves` | Numbers at the time of `metadata_at` |
| `audio_track`, `dubbed_audio` | Which audio track was downloaded |
| `status` | `clip`, `compilation`, `teaser`, `too_short`, `episode_trailer`, `full_reupload`, `no_match`, `download_failed` |
| `pieces` | All matched pieces: `ep`, `ep_start`, `ep_end`, `clip_start`, `clip_end`, `shift`, `mean_agree` (seconds) |
| `kept` | The pieces kept as clips (30 s–3 min) |
| `cold_open` | If the clip starts with a piece from later in the episode, that piece |

### One moment

`ep` (episode id), `ep_start`, `ep_end` (seconds in the episode), `uploads` (clip URLs), `platforms`, `uploaders` (distinct accounts). After merging, each moment also gets `moment_id`, `podcast`, `people`, `n_uploaders` and `max_views`.

## Local folders (not sent)

```
cache/<podcast>/episodes/   <youtube_id>.m4a|webm + .info.json + .npy fingerprint
cache/<podcast>/clips/      <platform>_<id>.<ext> + .info.json
output/<podcast>/           episodes.json, queries.txt, candidates.json, clips_meta.json,
                            results.json, spotcheck.md, spotcheck.json
```

Keep `cache/` until ammar confirms your file merged fine. The next step (running Stage 1 on ~15 minutes around each moment) may reuse the episode audio.
