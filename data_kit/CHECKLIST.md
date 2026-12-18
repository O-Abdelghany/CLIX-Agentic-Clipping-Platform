# Quality checklist (do this for every podcast before you send)

Takes about 15 minutes. If a check fails, **don't send yet**: tell ammar and attach the files named in the check.

## 1. Spot-check 10 matches by ear (the most important check)

Run `python collect.py spotcheck my_config.json`, then open `output\<podcast>\spotcheck.md`.

For each of the 10 rows:
1. Open the **clip** link. Note the first sentence you hear.
2. Open the **episode** link. It starts at the second where the code says the clip begins.
3. Listen for about 15 seconds. Do you hear the **same words** (maybe without music or effects)?
4. Write `yes` or `no` in the last column.

Pass = **10 out of 10 "yes"**. Even one "no" means stop and send `spotcheck.md` and `results.json` to ammar.

The `auto` column is a second, independent audio test. Above 0.5 means clearly the same audio. A low number doesn't mean wrong: clippers often add loud music. That's why you listen.

## 2. Look at the numbers

`python collect.py match my_config.json` prints a line like
`{'clip': 40, 'no_match': 120, 'too_short': 8, 'download_failed': 12, ...} -> 35 distinct moments`.

| Check | Good | If not |
|---|---|---|
| `download_failed` | under 20% of candidates | You were probably blocked. Wait a few hours and run `get-clips` again. For Instagram, check your cookies. |
| Kept clips (`clip` + `compilation`) | at least ~30 per podcast | Look for more clip accounts and manual links. Or the podcast isn't clipped much: tell ammar. Maybe pick another. |
| Distinct moments | at least ~20 per podcast | Same as above. |
| Fan/clipper accounts | at least 3 per podcast (find-clips prints the count) | Go back to step 3b, part A. If the show truly has fewer, write why when you send the file. |
| `episode_trailer` | a small share | If most clips are "trailer", this show's clips come from its opening montage: tell ammar. |
| Many `no_match` from one account | — | That account probably posts other shows. Add `keywords` for it or remove it. |
| Episodes with zero moments | a few is fine | Swap that episode for a spare (README, "members-only" note). |

## 3. No dubbed audio

`get-episodes` prints `DUBBED` if YouTube gave a dubbed track. That file is deleted automatically. If you saw it more than once, tell ammar.

## 4. Before sending

- [ ] Spot-check 10/10 "yes"
- [ ] The numbers above look fine
- [ ] Ran `python collect.py package my_config.json`
- [ ] Sending **only** `output\share\<you>__<podcast>.json`, not `cache\`, `cookies\` or `my_config.json`
