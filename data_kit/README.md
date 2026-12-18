# CLIX clip collection kit (for teammates)

**What this does:** for a podcast you are given, it collects short clips that people posted (YouTube Shorts, TikTok, Instagram), finds the exact second each clip comes from inside the full episode, and saves the result in one file you send to ammar. Those moments become the training data for the CLIX clip scorer.

**How it finds a clip inside an episode:** by sound, not by words. It makes an "audio fingerprint" of the episode and of the clip and slides one along the other until they line up. On the Podcast 360 test it found 33 clips with 0 wrong matches, about 2 seconds per clip on a normal laptop CPU. No GPU and no AI model are needed.

## Easiest way: let Claude run it for you

### A. Install Claude Code (once)

You need a **paid Claude plan** (Pro, Max, Team…). The free claude.ai plan doesn't include Claude Code. If you don't have one, skip to Part 1 and run the kit by hand. It's the same process.

**Option 1: the terminal (recommended)**

1. Open **PowerShell** (the prompt starts with `PS C:\...`) and run:
   ```powershell
   irm https://claude.ai/install.ps1 | iex
   ```
   It shows no progress while it downloads. Wait until it finishes. No Administrator rights are needed.
2. **Close PowerShell and open a new one.** Windows only finds new programs in new windows.
3. Check it:
   ```powershell
   claude --version
   ```
   It should print a version number.
   - If it still says `'claude' is not recognized`, the install folder isn't on your PATH yet. Run this, then open a new PowerShell:
     ```powershell
     [Environment]::SetEnvironmentVariable("Path", [Environment]::GetEnvironmentVariable("Path","User") + ";$env:USERPROFILE\.local\bin", "User")
     ```
   - Alternative installer: `winget install Anthropic.ClaudeCode`
4. Optional but recommended: install Git for Windows (`winget install Git.Git`). Claude Code works better with it.

**Option 2: the Claude desktop app.** Install it from https://claude.ai/download, open the **Code** tab, and choose the kit folder as the folder to work in.

### B. Get the kit (once) and start Claude in it

The kit is in the CLIX team repo, folder `data_kit`. Make a **separate copy of the repo just for data work**, on a drive with plenty of space, so kit updates never mix with your own code:
```powershell
winget install Git.Git          # if you don't have git yet (then open a new PowerShell)
git clone https://github.com/O-Abdelghany/CLIX-Agentic-Clipping-Platform.git D:\clix_data
cd D:\clix_data\data_kit
claude
```
The first time, Claude Code opens your browser to sign in. Always start Claude **inside `data_kit`** (the folder with `CLAUDE.md` and `collect.py`), so it reads `CLAUDE.md`, the instructions written for it.

**Updates:** every time you start, Claude runs `git pull` to get the newest kit and then `python collect.py upgrade my_config.json`, which re-runs only what the new version changed (see `CHANGELOG.md`). Your downloads, results, cookies and config are never in git, so an update can't touch them.

**Used the old zip kit before?** Claude moves your data (`my_config.json`, `cookies`, `cache`, `output`, your `manual_urls_*.txt`) from the old folder into `data_kit` for you, after asking. Then it runs `upgrade`.

### C. Paste the start prompt

Open `START_PROMPT.md`, fill in your name and podcasts, and paste the prompt into Claude. Claude then checks your setup, builds your config with you, runs the steps, and stops to ask you at the important points: guest names, cookies, and listening to the spot-check. The rest of this README is the same process done by hand, and Claude follows it too.

---

Everyone must use this kit as it is, so all our data has the same quality. **Don't edit the files in `kit/`.** If something looks wrong, tell ammar.

---

## Part 1: Setup (once, about 20 minutes)

Open **PowerShell** (Start menu, type "PowerShell"). Run each line, one at a time.

### 1. Install the tools

```powershell
winget install Python.Python.3.12
winget install Gyan.FFmpeg
winget install DenoLand.Deno
```

- **Python** runs the code.
- **FFmpeg** reads audio files.
- **Deno** is needed by yt-dlp (the downloader) to download from YouTube since late 2025. Without it YouTube downloads fail.

**Close PowerShell and open a new one** so Windows finds the new tools. Check them:

```powershell
python --version
ffmpeg -version
deno --version
```

If `python` opens the Microsoft Store instead, install Python from python.org and tick **"Add python.exe to PATH"** in the installer.

### 2. Put the kit somewhere with free space

Clone the repo to a drive with **at least 10 GB free per podcast** (see B above), e.g. `D:\clix_data`. Episode audio is about 40 MB per episode, so 25 episodes are about 1 GB. The rest is clips and room to spare.

```powershell
cd D:\clix_data\data_kit
```

### 3. Install the Python packages

A "virtual environment" (`.venv`) keeps these packages separate from anything else on your PC.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If PowerShell says running scripts is disabled, run this once, then try again:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

**Every time** you open a new PowerShell to work, first run:
```powershell
cd D:\clix_data\data_kit
.venv\Scripts\Activate.ps1
```
You'll see `(.venv)` at the start of the line.

Once a week, update the downloader, because the sites keep changing:
```powershell
pip install -U "yt-dlp[default]"
```

### 4. Make your config file

Copy `config.example.json` to `my_config.json` and open it in Notepad or VS Code. Fill in:

| Field | What to write |
|---|---|
| `person` | Your name in small English letters, e.g. `"omar"` |
| `slug` | Short name of the podcast, small letters, e.g. `"waie"` |
| `channel_url` | The podcast's YouTube channel, e.g. `https://www.youtube.com/@channelname` |
| `show_names` | How the show is written in titles, in Arabic **and** English |
| `hosts` | Host names, Arabic and English (also franco if people write it that way) |
| `accounts` | Accounts that post clips of this show. See "Where to find clips" below. |
| `manual_urls_file` | A text file where you paste clip links by hand (copy `manual_urls_example.txt`) |

`top_episodes` = 20 and `normal_episodes` = 5 are the agreed numbers: the 20 most viewed episodes plus 5 ordinary ones, so the model also sees normal episodes. Don't change them unless ammar says so. To add more podcasts, add another `{...}` block inside `"podcasts": [ ]`.

### 5. Instagram cookies (only if you'll use Instagram links)

(Searching happens in your browser, see "Where to find clips". These cookies are only for **downloading** the reels you found.)

Instagram only lets signed-in people download reels, so yt-dlp needs your browser's "cookies" (the small files that keep you signed in).

1. Install the browser extension **"Get cookies.txt LOCALLY"** (Chrome or Firefox).
2. Open instagram.com, sign in, click the extension, and click **Export**.
3. Save the file as `D:\clix_data\data_kit\cookies\instagram_cookies.txt`.

Why not read cookies straight from Chrome? Since mid-2024, Chrome on Windows encrypts its cookies in a way yt-dlp often can't read. If you use **Firefox**, you can instead put `"from_browser": "firefox"` in the cookies block and delete the `"file"` line.

**TikTok:** downloads usually work without cookies. If TikTok downloads start failing with login or block errors, export TikTok cookies the same way, add their lines to the same cookies file (or use a second file), and set `"use_for": ["instagram", "tiktok"]` in the config.

**Your cookies file is like your password. Never send it to anyone, including ammar.** Using a second Instagram account is safer.

### 6. Check that everything is ready

```powershell
python collect.py check my_config.json
```

Every line should say `OK`. Fix any line marked `FIX`. It tells you how.

To be sure the matching code works on your PC (no internet needed, about 1 minute):
```powershell
python -m unittest tests.test_offline
```
It should end with `OK`.

---

## Part 2: Choosing a podcast (ammar may assign them)

Good podcast:
- Egyptian or Arab-world podcast with **full episodes free on YouTube**.
- **People actually clip it:** you can find many clips on TikTok, Instagram or Shorts, from the official account or fans. We pick podcasts by **clip quality**, not by episode views.

Avoid:
- TV shows whose full episodes aren't freely online (we can't match clips without the full episode).
- Reaction-style shows (the "clip" is someone else's content).
- Shows whose clips are mostly teasers or trailers (several short lines stitched together).

## Where to find clips

The code collects clips from three places:

1. **YouTube search (automatic).** For each episode it searches "guest name + show name" and "guest name + host name".
2. **Accounts (automatic).** Every account you list under `accounts` in the config. It reads their latest videos and keeps 20 s to 10 min videos. Look for:
   - The show's official TikTok, Instagram and YouTube Shorts (`"source": "official"`)
   - The host's own accounts (`"host"`)
   - Fan clipper accounts for this show (`"fan"`)
   - **Multi-podcast clipper accounts** that clip many shows (`"multi"`). Give them `"keywords"` (the show and host names) so only their posts about your podcast are kept. Example: TikTok @reposted_.0 clips Ma3 Kamel E7tiaty and The Excellent Saturday.

   To find accounts, search TikTok and Instagram for the show name and the guests' names (Arabic, English and franco spellings) and see who keeps posting clips.
3. **Fan and clipper pages + TikTok/Instagram search, in your own browser (REQUIRED).** Fan pages are a **core** source for us, not an extra. Most clips are made by fans, and they show which moments real clippers pick. Target: **at least 3 fan or clipper accounts per podcast**, TikTok first, then Instagram. If a show really has fewer, write down why (e.g. "only the official account clips it").
    The downloader (yt-dlp) can download **one** TikTok or Instagram video when you give it the link. It **can't search** TikTok or Instagram, and it can't list an Instagram account's reels. So the search happens in your normal browser, where you're signed in:
   - Run `python collect.py search-links my_config.json`. It writes `output\<podcast>\search_links.html`, a page with ready-made TikTok and Instagram search links for every episode (guest + show, guest + host).
   - Open a link, scroll down until no new videos load, press **F12**, open **Console**, paste the one-line command shown on that page, and press Enter. That copies every video link on the page.
   - Paste the copied links at the end of your manual links file. Plain links are fine; the account is read from the link or the download.
   - The same trick works on **profile pages**: open a fan account on TikTok, or on Instagram (Reels tab), scroll, and use the same Console line.
   - **TikTok fan accounts:** better to add them to `accounts` in the config with `"source": "fan"`. The kit then reads all their videos automatically.
   - **General fan pages** post good moments from **many** podcasts (e.g. Abdelaty one day, ABtalks the next). They count as fan accounts for every podcast they give clips to. Put them in `shared_fan_accounts.txt` (one link per line). The kit reads every page in that file for **each** of your podcasts and keeps only posts that name the show, the host or one of your guests. Clips of other shows are dropped by matching anyway. The file already has the general pages found in ammar's run. **Found a new general page? Add it to the file and tell ammar**, so everyone gets it in the next kit.
   - **Instagram fan accounts:** paste their copied reel links under a line `## fan account_name`, so the kit knows they're fan clips from that account:
     ```
     ## fan some_instagram_clipper
     https://www.instagram.com/reel/AAA/
     https://www.instagram.com/reel/BBB/
     ```
4. **Links you paste by hand (`manual_urls_file`).** One per line, as `link | source | account` (`source` and `account` are optional). Also use this for any good clip you find while browsing.

Clips of the **wrong** show don't hurt: the matcher simply finds no match and drops them. Missing clips is the bigger loss.

---

## Part 3: Run it (per podcast)

Run these steps in order. Each step can be stopped (Ctrl+C) and run again: finished work is skipped. To run one podcast only, add `--podcast waie` at the end.

| # | Command | What it does | Time |
|---|---|---|---|
| 1 | `python collect.py episodes my_config.json` | Lists the channel's episodes and picks 20 top + 5 normal (+3 spares). Writes `output\<podcast>\episodes.json` and `queries.txt`. | 1 min |
| 2 | **You:** open `output\<podcast>\queries.txt` | The guest names are **guessed** from titles. Fix them and add other spellings separated by `;`, e.g. `K0ty6m3jK08 \| إياد الموجي ; اياد الموجى ; Eyad Elmogy` | 10 min |
| 3 | `python collect.py get-episodes my_config.json` | Downloads episode audio (the **original** track, see below) and makes the fingerprints. | ~30 min |
| 3b | `python collect.py search-links my_config.json` (**required**) | Page of TikTok and Instagram search links. **Part A:** find at least 3 fan or clipper accounts. **Part B:** search each episode's guest. Paste the links into your manual links file (see "Where to find clips"). | 30–60 min of your time |
| 4 | `python collect.py find-clips my_config.json` | Searches YouTube, reads the accounts, adds your manual links. Writes `candidates.json`. | 5–20 min |
| 5 | `python collect.py get-clips my_config.json` | Downloads each clip's audio (small) and its numbers: views, likes, comments, upload date, account, followers if shown. | ~10 s per clip |
| 6 | `python collect.py match my_config.json` | Finds each clip inside the episodes, applies the filters, merges duplicates. Writes `results.json`. | ~2 s per clip |
| 7 | `python collect.py spotcheck my_config.json` | Picks 10 random matches and writes `spotcheck.md` with links. **You listen and confirm.** See CHECKLIST.md. | 15 min |
| 8 | `python collect.py package my_config.json` | Writes `output\share\<you>__<podcast>.json`. **Send this file to ammar.** | seconds |

If an episode is members-only, deleted or has almost no clips, open `episodes.json`, set its `"use"` to `false`, set a spare's `"use"` to `true`, and run from step 3 again.

### What the filters do (same rules for everyone)

- Each **continuous matched piece of 30 s to 3 min** is kept as one clip. A compilation gives several clips.
- **Jump cuts** (the clipper removed pauses or words) are joined back into one piece.
- **Dropped:** teasers (only short scattered pieces), pieces under 30 s, full re-uploads (more than ~3.5 min matched), and copies of the episode's opening trailer (pieces from the first 2.5 minutes).
- **Duplicates:** the same moment posted by several accounts or platforms (same episode, more than 50% overlap) becomes **one moment**. The number of different uploaders is kept, because a moment that several clippers chose is a stronger example.

### Going slow (so we don't get blocked)

- The kit waits between downloads and uses only 2 at a time. Don't change that, and **don't run two copies at once**.
- If many downloads fail with "429", "Sign in to confirm you're not a bot", "rate-limit" or "login required", **stop for a few hours**. Then run the same step again: it only retries the failed ones.
- Don't use a VPN while downloading. It makes blocks more likely.

### Why "original audio track" matters

YouTube sometimes serves an **AI-dubbed** audio track (German, Spanish…) instead of the Arabic original. A dubbed episode can't be matched and would ruin the data. The kit always asks for the track marked "original". If a dubbed track still comes, it deletes the file and tells you. If you see that message more than once, update yt-dlp and tell ammar.

---

## Stage 1 on your episodes (after `match`)

This runs the team's Stage 1 (transcript, speakers, voice, laughter/music) on every **whole** episode that has at least one matched clip. It is the input for the dataset builder. About 2–3 minutes per 2-hour episode with a GPU.

1. **Get the latest team code** in the team repo folder (the folder that holds `data_kit\`): `git pull` on `main`. Set up Stage 1 once as in `docs\STAGE1_HOWTO.md` (venv `.venv`, `requirements-stage1.txt`, FFmpeg).
2. **Make your OWN free keys** (never use someone else's; each key has its own free limit):
   - Groq: sign up at console.groq.com, then API Keys -> Create. Free tier.
   - Hugging Face: sign up at huggingface.co, Settings -> Access Tokens -> new **Read** token. Then open huggingface.co/pyannote/speaker-diarization-community-1 while signed in and **accept its conditions**, or speakers will fail.
   - Put them in the team repo's `.env` (copy `.env.example`): `GROQ_API_KEY=...` and `HF_TOKEN=...`. Leave `PYANNOTEAI_API_KEY` empty (it is a paid service after a trial; the free local model is used instead). `.env` is never committed.
3. **Speaker count (recommended):** in `my_config.json`, add to each podcast `"speakers": 2` (hosts + usual guests), and for episodes that differ `"speakers_by_episode": {"<youtube id>": 3}`. Leave it out if you are not sure: a wrong number is worse than none.
4. Run:
   ```
   python collect.py stage1 my_config.json
   ```
   Finished episodes are skipped, so you can stop it and run it again. Output: `stage1_out\<episode_id>\stage1\`. Time per episode: `stage1_out\stage1_log.jsonl`. If an episode fails, its log is `stage1_out\<episode_id>\stage1_run.log`.
5. Report to ammar: how many episodes, the total time, and anything that failed (send `stage1_log.jsonl`, and the `stage1_run.log` of failed episodes). Don't send the Stage 1 folders yet; ammar will say how.

Optional settings (a `"stage1"` block at the top of `my_config.json`): `"root"` (output folder), `"team_repo"`, `"python"`, `"env_file"`, `"language"` (default `"ar"`), `"which"` (`"matched"` default, or `"all"` episodes). Per podcast: `"episode_audio_dir"` and `"results_file"` if your files are somewhere else.

## Adding more later

- **Another podcast:** add a block to `podcasts` in `my_config.json` and run the steps with `--podcast <slug>`. Your other podcasts aren't touched.
- **More episodes:** put their YouTube ids in that podcast's `episode_ids`, run `episodes` again (only new ones are added), fill their guests in `queries.txt`, and run the rest of the steps. Finished downloads are skipped.

## Files

```
data_kit\
  collect.py            the steps above
  merge.py              ammar uses this to merge everyone's files
  kit\match.py          audio fingerprint matcher      (exact copy of ammar's, don't edit)
  kit\run_test.py       filters: 30 s–3 min, teasers…  (exact copy of ammar's, don't edit)
  kit\spotcheck.py      independent audio check        (exact copy of ammar's, don't edit)
  kit\engagement.py     views/likes vs the account     (exact copy of ammar's, don't edit)
  config.example.json   copy to my_config.json
  manual_urls_example.txt
  CLAUDE.md             instructions for Claude (if you run the kit with Claude Code)
  START_PROMPT.md       the prompt to paste into Claude Code
  CHECKLIST.md          quality checks before you send
  FORMAT.md             what's inside the files (for merging)
  tests\                offline test on fake audio
  cache\                downloaded audio (big, stays on your PC, don't send)
  output\<podcast>\     episodes.json, queries.txt, candidates.json, clips_meta.json, results.json, spotcheck.md
  output\share\         the file(s) you send to ammar
```

Only send the files in `output\share\`. Never send `cache\`, `cookies\` or `my_config.json`.
