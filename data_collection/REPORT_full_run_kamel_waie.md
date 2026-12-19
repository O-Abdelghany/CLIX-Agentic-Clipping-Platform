# CLIX clip dataset: full run on Ma3 Kamel E7tiaty and Waie (2026-12-17/18)

## Result

| Podcast | Episodes | Candidates | Uploads kept | Pieces kept | Distinct moments | Spot-check confirmed |
|---|---|---|---|---|---|---|
| Ma3 Kamel E7tiaty | 22 | 995 | 255 | 255 | 206 (in 20 episodes) | 250 of 255 pieces (98%) |
| Waie | 25 | 1,234 | 52 | 56 | 48 (in 20 episodes) | 48 of 56 pieces (86%) |
| **Total** | 47 | 2,229 | 307 | 311 | **254** | |

- A **piece** is one continuous part of an episode inside an upload. A compilation can hold several pieces.
- A **moment** is the same piece of episode no matter who posted it. Uploads of the same part of the same episode (overlap > 50%) are merged into one moment.
- Moments last 31 s to 177 s, with a median of 61 s for both podcasts.
- Instagram for Kamel has 0 clips because no Kamel Instagram candidates were collected. The browser was logged out, so only the newest reels were visible.

## Kept uploads per platform and source

Ma3 Kamel E7tiaty (TikTok 229, YouTube 26):

| platform | source | kept | no_match | too_short | teaser | episode trailer | full re-upload | download failed |
|---|---|---|---|---|---|---|---|---|
| TikTok | fan accounts | 63 | 12 | 3 | 0 | 2 | 0 | 0 |
| TikTok | host (Abdelaty) | 51 | 15 | 10 | 1 | 2 | 0 | 2 |
| TikTok | multi-podcast fan pages | 81 | 414 | 29 | 6 | 2 | 3 | 1 |
| TikTok | official | 34 | 13 | 8 | 0 | 3 | 10 | 0 |
| YouTube | fan channels | 11 | 41 | 0 | 0 | 2 | 2 | 1 |
| YouTube | multi-podcast channels | 6 | 1 | 2 | 0 | 1 | 0 | 0 |
| YouTube | official Shorts | 9 | 1 | 5 | 0 | 1 | 0 | 0 |
| YouTube | search (name + guest) | 0 | 140 | 2 | 1 | 0 | 4 | 0 |

Waie (YouTube 25, TikTok 21, Instagram 6):

| platform | source | kept | compilation | no_match | too_short | teaser | full re-upload | download failed |
|---|---|---|---|---|---|---|---|---|
| Instagram | official | 6 | 0 | 6 | 0 | 0 | 0 | 0 |
| TikTok | fan accounts | 1 | 0 | 165 | 2 | 12 | 0 | 0 |
| TikTok | official | 18 | 2 | 164 | 2 | 6 | 0 | 0 |
| YouTube | fan channels | 6 | 2 | 77 | 2 | 1 | 0 | 0 |
| YouTube | host's channel | 10 | 0 | 586 | 3 | 1 | 5 | 3 |
| YouTube | official | 0 | 0 | 11 | 0 | 2 | 0 | 0 |
| YouTube | search (name + guest) | 7 | 0 | 127 | 1 | 2 | 4 | 0 |

### Who the kept clips come from

**Kamel:**

| Account | Kept clips |
|---|---|
| necter5699 (fan) | 63 |
| mohammedabdelatytaha (host) | 51 |
| taher.abouzaid42 (multi-podcast fan) | 46 |
| m3kamele7tiaty (official) | 34 |
| reposted_.0 (multi-podcast fan) | 30 |
| others | 31 |

**Waie:**

| Account | Kept clips |
|---|---|
| waiepodcast TikTok | 20 |
| two fan YouTube channels | 11 and 9 |
| waie.podcast Instagram | 6 |
| others | small numbers |

## What the numbers say

- **Most candidates are not from our episodes.** This is expected. Multi-podcast fan pages post many shows, and YouTube search and the Waie host's channel return lots of other content. The matcher drops these as `no_match`. That is the filter working, not a failure.
- **Booster, the number of distinct uploaders per moment:**
  - Kamel: 173 moments have 1 uploader, 25 have 2, 5 have 3, 1 has 4 and 2 have 5.
  - Waie: 45 moments have 1 uploader, 2 have 2 and 1 has 3.
  - 18 Kamel moments and 3 Waie moments appear on more than one platform.
- **Waie is the smaller and weaker set.** It has fewer clipped moments, and its spot check confirms fewer of them (86%).
- **Cold opens:** 2 in Kamel and 1 in Waie.

## Engagement, so weak clips can be down-weighted

Engagement is in `results_<podcast>_engagement.json`. Each clip gets:
- views, likes, comments, upload date and followers (followers mostly on YouTube only)
- `views_per_day`
- `like_rate`: likes ÷ views
- `rel_views`: views ÷ the median views of the same account in this run. It is left empty for accounts with fewer than 5 clips.

| | Kamel kept | Waie kept |
|---|---|---|
| Median views | 31,400 | 5,240 |
| Median likes | 938 | 303 |
| Fewer than 10 likes | 10 | 3 |
| Below 0.2× their account's usual views | 36 | 12 |

Nothing is dropped yet. This is the information needed to drop or down-weight clips later.

## Spot check (independent of the matcher)

- **How it works:** it compares the spectral envelope of the clip with the episode at the matched time, over 10 s, and also against a wrong place 300 s away.
- **A bug I fixed:** the first version cut the episode audio with fast seeking. In these episode files (`.mp4` downloaded as HLS fragments), fast seeking lands several seconds off later in the file, so good matches looked bad. I checked 3 flagged clips by hand and all were real matches (correlation 0.97–1.04). The check now decodes each episode once and slices it exactly.
- **Results after the fix**, testing the middle of each piece and then 4 more positions for pieces that scored low:

| | Kamel | Waie |
|---|---|---|
| Middle of the piece ≥ 0.8 | 237 | 40 |
| Middle 0.5–0.8 | 6 | 1 |
| Middle low, but ≥ 0.8 at another position | 7 | 4 |
| Middle low, 0.5–0.6 at another position | 0 | 3 |
| Not confirmed (best < 0.5) | 5 | 8 |

- **Why the "match at the start, then drop" pattern appears:** the clip usually adds music or effects partway through. The audio fingerprint still agrees with the episode (0.65–0.90, where random is 0.50 ± 0.01), but the envelope check cannot see through heavy music.
- **What to do with the 13 unconfirmed pieces:** treat them as "check by hand" before training. They are listed in `results_<podcast>_spotcheck.json` with corr < 0.5. In the proof test, every unconfirmed piece I checked against the episode captions turned out to be correct.

## Timing

- Matching takes a median of 2.4 s per clip for Kamel and 3.5 s for Waie, which has 25 episodes. A few long videos (full re-uploads) take minutes.
- The runs were interrupted 3 times by disconnects. Matching now saves after every clip (`results_*.json.partial.jsonl`) and resumes from there. `finish_run.ps1` runs the remaining steps on its own, so a dropped Claude session no longer stops the work.

## Files (all in `data_collection/`)

- `results_kamel.json`, `results_waie.json`:
  - every candidate with its status and kept pieces (episode, `ep_start`/`ep_end`, `clip_start`/`clip_end`, agreement)
  - `moments` with uploaders and platforms
- `results_*_engagement.json`: engagement per clip.
- `results_*_spotcheck.json`: the check score and a YouTube link that opens the episode at the matched second.
- The audio is in `cache/` (git-ignored).

## Changes to share with the teammate kit

- `run_test.py`: saves after every clip and resumes from that checkpoint.
- `spotcheck.py`: exact slicing instead of fast seek, and it skips unreadable files instead of crashing.
- New scripts: `engagement.py`, `summarize.py`, `finish_run.ps1`.

## Next

The next step is Stage 1 input. For each confirmed moment, download about 15 min of episode **video** around it, with the original Arabic audio track. Also download random parts of the same episodes to use as 0s.
