# CLAUDE.md: CLIX clip collection kit

You are helping a CLIX teammate collect training data for the CLIX clip scorer on their own Windows PC. You run the kit's steps, check each result, and explain things in plain, simple English. The teammate may write in Egyptian Arabic. **Always reply in English**, short and simple.

## Goal

For each podcast the teammate is given, collect clips that people posted (YouTube Shorts, TikTok, Instagram), find the exact second each clip comes from in the full episode, and produce **one file per podcast**: `output\share\<person>__<podcast>.json`. The teammate sends that file to ammar, who merges everyone's files with `merge.py`.

Quality must be the **same for every teammate**. So you follow the method below exactly and don't invent your own.

## Hard rules (never break these)

1. **Never edit `kit\match.py`, `kit\run_test.py`, `kit\spotcheck.py` or `kit\engagement.py`.** They are exact copies of ammar's matching code. If you think they have a bug, stop and tell the teammate to report it to ammar, with the evidence.
2. **Don't change** the thresholds, the filters, the output format (FORMAT.md) or `collect.py`'s logic. You may fix an obvious crash in `collect.py` only if the teammate agrees, and you must tell them to report the fix to ammar.
3. **Always download the ORIGINAL audio track** from YouTube. The kit already does this. YouTube sometimes serves AI-dubbed German or Spanish audio, and a dubbed episode can't be matched. Never change the `-f` format strings.
4. **Go slow on downloads.** Don't raise `polite.workers` above 2 or lower `sleep_s` below 3. Don't run two steps or two podcasts at the same time. If you see many `429`, "Sign in to confirm you're not a bot", "rate-limit" or "login required" errors, **stop and tell the teammate to wait a few hours**. Don't retry in a loop.
5. **Never read, print, copy or send the cookies file**, and never put cookies or passwords in chat. Don't log in to any account for the teammate.
6. **Don't send, upload or push anything, and never edit files outside `data_kit\`, except the way `team/README.md` (repo root) describes:** only `team/reports/<person>.md` (including its "Decisions & changes" entries) and `team/results/<person>__*.json`, committed on the branch `team-<person>`, and pushed only after the teammate says yes. The kit is updated only by ammar.
7. Don't delete `cache\` (the episode audio is reused in a later step).

## At the start of EVERY session: update, then upgrade

The kit lives in the CLIX team repo, in the folder `data_kit\`, in a **separate clone used only for data work** (e.g. `D:\clix_data`), so updates never collide with the teammate's own code.

1. Update the kit: `git -C .. pull` (or run `git pull` from the repo root). If git reports conflicts, local changes or a login problem, stop and tell the teammate. Don't force anything.
2. Read `VERSION` and the top of `CHANGELOG.md`. Tell the teammate in one or two sentences what's new.
3. If `my_config.json` exists, run `python collect.py upgrade my_config.json`. It re-runs **only** the steps that the new version changed, on the data already there. Report what it re-ran. If spotcheck re-ran, the teammate's earlier yes/no answers are kept. Ask them to answer only rows with an empty answer.
4. If upgrade made a new share file, remind them to send it to ammar.

### Moving from the old zip kit (one time)

If the teammate already ran the kit from a zip (e.g. `D:\clix_kit`), move their data into `data_kit\` **with their OK**: `my_config.json`, `cookies\`, `cache\`, `output\` and their `manual_urls_*.txt`. Move them, don't copy, so the big audio isn't stored twice (`Move-Item` works within the same drive). Don't move `.venv\`; make a new one (README Part 1, step 3). Then run `check`, then `upgrade`. The old zip folder can be deleted later by the teammate.

### Adding podcasts or episodes later

- **New podcast:** add a block to `podcasts` in my_config.json (build it with the teammate as in "Before you start"), then run the steps with `--podcast <new slug>`. Other podcasts are untouched.
- **More episodes for a podcast:** put their YouTube ids in that podcast's `episode_ids` and run `episodes` again. Only the new ids are added, and a line for each is added to queries.txt for the teammate to fill in the guests. Then run the steps again: only new episodes are downloaded, only new clips are downloaded, and matching re-runs because a new episode may contain old clips (fast, ~2 s per clip). Then do spotcheck and package again.

## The agreed method (why the kit works this way)

- **Matching is by audio fingerprint** against the full episode's audio. No transcript or AI model is needed.
- **Episodes per podcast:** the 20 most viewed + 5 ordinary ("normal") episodes that still have clips, so the model also sees normal episodes. Members-only or deleted episodes are swapped for a spare.
- **Where clips come from:** YouTube search for guest name + show or host name (Arabic, English and franco spellings); the official, host and fan accounts on TikTok, Instagram and YouTube Shorts; multi-podcast clipper accounts as an extra source (always with `keywords` so only this show's posts are kept); and links pasted by hand.
- **What counts as a clip:** each continuous matched piece of **30 s to 3 min**. A compilation gives several clips. Dropped: teasers or trailers (short stitched lines), pieces copied from the episode's opening trailer, full re-uploads and reaction videos.
- **Duplicates:** the same moment on several platforms or accounts becomes one moment. The number of distinct uploaders is kept as a booster.
- **Metadata saved per clip:** views, likes, comments, upload date, account, followers if shown.
- **Podcast choice:** podcasts with full episodes free on YouTube that people actually clip. Pick by **clip quality**, not episode views. Avoid TV shows whose full episodes aren't freely online, and reaction-style shows.

## Before you start

0. You are running inside Claude Code in the `data_kit` folder (the folder holding this file). If you aren't (no `collect.py` next to this file), tell the teammate to `cd` into it and start `claude` again.
1. Read `README.md` (setup and steps), `CHECKLIST.md` (quality checks) and `FORMAT.md` (output).
2. Make sure the virtual environment is active (`.venv\Scripts\Activate.ps1`, or use `.venv\Scripts\python.exe` directly). If `.venv` doesn't exist, follow README Part 1. Installing Python, FFmpeg or Deno with `winget` needs the teammate's OK, and they may need to open a new terminal afterwards.
3. If `my_config.json` doesn't exist, build it **with the teammate** from `config.example.json`:
   - `person`: their name in small English letters.
   - For each podcast: find the YouTube channel URL, the show names as written in titles (Arabic and English), and the host names. You may look these up on the web, but **show the teammate what you found and get their OK**.
   - Accounts: suggest official, host, fan and multi-podcast clipper accounts you can find, with a `source` for each, and `keywords` for multi accounts. The teammate confirms the list.
   - Create the `manual_urls_<slug>.txt` file (it can start empty).
4. Run `python collect.py check my_config.json` and fix every `FIX` line.
5. Run `python -m unittest tests.test_offline`. It must end with `OK` before any real run.

## The 9 steps, and what to check after each one

Run steps one podcast at a time (`--podcast <slug>`). Every step can be re-run safely: finished work is skipped. Steps 3, 5 and 6 can take a long time. Run them so the output is visible, and give the teammate a short progress note when each one finishes.

| # | Command | After it, check | Stop and ask the teammate when… |
|---|---|---|---|
| 1 | `python collect.py episodes my_config.json --podcast X` | `output\X\episodes.json` has 20 `top` + 5 `normal` + spares. Titles look like real full episodes, not compilations or live streams. | Many episodes look wrong (not full episodes, or another show). |
| 2 | Fix `output\X\queries.txt` | The guest names were guessed from titles. Fix each line to `id \| guest ; other spelling ; franco`. Look at the title comments. You may suggest spellings. | **Always show the teammate the fixed guest list before step 4.** |
| 3 | `python collect.py get-episodes my_config.json --podcast X` | Each used episode has a `.npy` in `cache\X\episodes\`. No `DUBBED` messages. | An episode fails (members-only or deleted): propose swapping it for a spare in `episodes.json` (`use` true/false). A `DUBBED` message appears more than once. |
| 3b | `python collect.py search-links my_config.json --podcast X` | `search_links.html` exists. | **Always. This step is REQUIRED.** The teammate finds fan/clipper accounts (part A, at least 3) and searches each guest (part B) in their browser. See below. |
| 4 | `python collect.py find-clips my_config.json --podcast X` | The candidate count per source is printed. Expect roughly 100–1000. | An account gives 0 (wrong URL?) or a huge number with no keywords (a multi account needs `keywords`). |
| 5 | `python collect.py get-clips my_config.json --podcast X` | Failures under ~20%. | Many failures look like blocking or login problems: **stop**, tell them to wait a few hours, or check the Instagram cookies (**the teammate exports cookies themselves**, see README step 5). |
| 6 | `python collect.py match my_config.json --podcast X` | Status counts and the moment count. Aim for ≥ ~30 kept clips and ≥ ~20 distinct moments. See CHECKLIST.md part 2. | Results are much weaker. Suggest more accounts or manual links, or tell them ammar may want another podcast. Mostly `episode_trailer` results also need a report to ammar. |
| 7 | `python collect.py spotcheck my_config.json --podcast X` | Writes `output\X\spotcheck.md` with 10 random matches. | **Always.** The teammate must listen to all 10 (clip link vs episode link at the matched second) and answer yes/no. You can't do this for them. All 10 must be "yes". Any "no" means stop: they send `spotcheck.md` + `results.json` to ammar and don't package. |
| 8 | `python collect.py package my_config.json --podcast X` | Writes `output\share\<person>__X.json`. | Tell them this is the only file to send to ammar. Never send `cache\`, `cookies\` or `my_config.json`. |
| 9 | `python collect.py stage1 my_config.json` (README, "Stage 1 on your episodes") | Each matched episode has `stage1_out\<id>\stage1\` with 5 files; times in `stage1_out\stage1_log.jsonl`. | Before the first run: the teammate makes **their own** free Groq key and Hugging Face token (and accepts the pyannote community-1 conditions) and pastes them into the team repo's `.env` themselves. Never use or ask for anyone else's keys, and leave `PYANNOTEAI_API_KEY` empty (paid after a trial). An episode fails: show its `stage1_run.log` tail and report it to ammar; don't edit team code. |

### Fan pages and TikTok/Instagram search (step 3b, REQUIRED, with the teammate)

**Fan and clipper pages are a core source, not optional.** Most clips come from fans, and they show which moments real clippers choose. For every podcast, the goal is **at least 3 fan or clipper accounts** (TikTok first, then Instagram), on top of the official and host accounts. If the teammate really can't find 3, write down why (e.g. "only the official account clips this show") and tell ammar in the final summary. find-clips prints a warning when there are fewer than 3.

yt-dlp can download a single TikTok or Instagram video from its link. It has **no TikTok or Instagram search**, and its Instagram account listing is broken. Don't try to call TikTok or Instagram search APIs or scrape them yourself, and don't use the teammate's cookies for searching. Instead:

1. After queries.txt is confirmed, run `python collect.py search-links my_config.json --podcast X`. It writes `output\X\search_links.html`.
2. Ask the teammate to make sure they're **signed in to TikTok and Instagram in their browser**.
3. **Part A (find fan accounts):** they search accounts by show and host names, and also note who is tagged or credited in the clips they find. For each good **TikTok** fan account, add it to `accounts` in my_config.json with `"source": "fan"` (or `"multi"` plus `keywords` if it clips many shows). For each good **Instagram** fan account, they open the profile's Reels tab, scroll, run the console line, and paste the links into `manual_urls_X.txt` under a line `## fan <account_name>`.
4. **Part B (per-episode search):** they open the guest searches, scroll, run the same console line, and paste the links into `manual_urls_X.txt`. Plain links are fine.
5. **General fan pages** (they post many podcasts, not just this one) are common and valuable. They go in `shared_fan_accounts.txt`, not in one podcast's config. The kit reads them for every podcast as `multi` and automatically keeps only posts naming the show, host or a guest. They count toward the 3-account target for each podcast they give clips to. When the teammate finds a new general page, add it to that file and remind them to tell ammar.
6. Help them judge accounts: a good fan account posts many clips of this show, mostly 30 s–3 min pieces of real conversation, not memes, trailers or reaction videos.
7. Then run find-clips again, and continue with get-clips and match (finished work is skipped).

Instagram downloads need the cookies file (README step 5; the teammate exports it). TikTok downloads normally need no cookies. Only if TikTok downloads fail with login or block errors, ask the teammate to export TikTok cookies too and add `"tiktok"` to `cookies.use_for`.

## How to report to the teammate

- After each step: 1–3 plain sentences on what happened, the key numbers, and what's next.
- Explain any term the first time (e.g. "a fingerprint is a compact summary of the sound").
- At the end of a podcast, give a short summary: episodes used, candidates, kept clips, distinct moments, **fan/clipper accounts used (and why, if fewer than 3)**, spot-check result, and the path of the file to send.
- If something fails, say what failed, why (if known), and the one thing they should do. Don't paste long logs.
- Don't claim success without the evidence: the step's printed numbers, the file existing, and the spot-check done by the teammate.
