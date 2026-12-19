# Proof test: finding Podcast 360 clips inside their episodes (2026-12-17)

**Result: yes, code can do it.** From 112 candidate videos, the code found **33 clips** inside their source episodes, which are **20 distinct moments**. All 33 were checked and every one points to the right episode and the right time. No false matches were found.

## What was tested

- **Episodes (9):** 6 high-view ones (0.85M–3M views) plus 3 normal ones (Peaktify 112K, Ashraf Hagar 72K, and Abu El Hazz, which is members-only, so it couldn't be downloaded). Audio only, lowest quality: 349 MB in total, about 2.5 minutes to download.
- **Candidate clips (112):**
  - 40 official YouTube Shorts
  - 30 official TikToks (@podcast360me)
  - 42 YouTube videos found by searching "guest name + بودكاست 360", ammar's host + guest idea, in Arabic and English
- **Instagram:** yt-dlp can download public reels without a login. But the newest @podcast360me reels are from March 2025 (Ramadan promos), so none fit these episodes. Searching for fan reels needs a login, so I skipped that here.

## How it works (no AI model, no transcript)

1. FFmpeg turns each audio file into mono 8 kHz.
2. **Fingerprint:** every 32 ms, 16 "up or down" bits that describe how the energy moves across 17 frequency bands. Silence and tiny changes get a neutral bit, so they can't cause false matches.
3. The clip is cut into 4 s chunks. Some chunks are searched against every episode at every position; FFT makes that fast. Each strong match votes for an (episode, time shift) pair.
4. Every chunk is then checked at the voted shifts. A chunk counts if at least 60% of its bits agree with the episode. Random audio scores 50% ± 1.2%, so 60% is far above chance. A chunk is dropped if two different places agree almost equally, because that means shared music or a jingle.
5. Chunks with the same shift join into **pieces**, and the piece edges are sharpened to about 0.1 s.
6. **Filters:**
   - Keep pieces of 30 s–3 min.
   - Join "jump cuts", where the clipper removed pauses or words.
   - Drop teasers (only short scattered pieces), too-short clips and full re-uploads.
   - Drop copies of the episode's opening trailer (pieces from the first 2.5 min).
   - Merge the same moment across platforms and count the uploaders as a booster.

## Results

| Outcome | Count | Why |
|---|---|---|
| **Kept clip** | **33** (20 YouTube, 13 TikTok) | One continuous piece, 33–119 s long. On average 99% of the clip's audio is matched. |
| No match | 67 | 41 guest-search results were the same guests on **other shows** (Al Jazeera, Sada Drama…), all rightly rejected. 26 official clips come from episodes not in the test (Abu El Hazz members-only, the jinn episode, the divorce episode). |
| Too short (< 30 s) | 4 | Official 25–26 s Shorts. |
| Episode trailer | 3 | Copies of the episode's opening montage, including 1 fan upload. |
| Teaser | 2 | Several short pieces, 6105–6148 s, in a 33 s clip. This is really one heavily edited moment (see "To tune"). |
| Download failed | 3 | 2 members-only Shorts, 1 deleted TikTok. |

**20 distinct moments:** 14 were posted on both YouTube and TikTok (same official account), and 6 on one platform only. The cross-platform dedupe works: the YouTube and TikTok copies of a clip land at the same episode second, give or take 0.1 s.

**Fan clips:** the guest-name search found only 1 real fan upload, and it was a copy of the episode trailer. For Podcast 360, fans clip little, so the official account is the main source. @reposted_.0, found by ammar, clips Ma3 Kamel E7tiaty and Excellent Saturday heavily, so the fan route matters for those podcasts. See `sources_notes.md`.

## Accuracy check (all 33 kept clips)

- **28/33** confirmed by an independent audio test. For a 10 s window, the spectral envelopes of the clip and the episode correlate at 0.80–1.0. At a wrong place 300 s away they score -0.06 to 0.5, mostly under 0.3. Timing error is under 0.35 s and usually under 0.05 s.
- **5/33** (Ashraf Hagar Shorts) scored low on that test because loud background music is added under the speech. I checked them with the episode's YouTube Arabic captions at the matched time instead. All 5 match the Short's title. For example, the Short "كنت تعرف ان عدم التوفيق هو إنك تجمع فلوس كتير" matched 495 s, and the captions there say "عدم التوفيق هنا ان هو ما يعرفش يجمع شويه فلوس كتير…".
- **0** wrong matches. Before the silence and music fixes, there were many; see below.
- `results_podcast360_spotcheck.json` has a YouTube link for each clip that opens the episode at the matched second, so anyone can listen and confirm.

## Speed

- Clip download: median 7 s (including a polite 1 s pause).
- Matching: median 1.9 s per clip, at most 6.6 s, against 9 episodes (about 16 hours of audio).
- Indexing an episode: about 7 s.
- The full test run takes about 4 minutes for 112 clips on the laptop CPU, with no GPU.

## Problems found and fixed

1. **YouTube served AI-dubbed audio.** Many Podcast 360 videos have auto-dubbed German, Spanish and other tracks. yt-dlp's "smallest audio" picked a German dub for 36 files, including 2 episodes. Fix: ask for the track marked "original" first. **This matters for every YouTube download in CLIX, including Stage 1.**
2. **Silence and the show's music matched everywhere.** Agreement reached 100% at random places. Fix: neutral bits for silence and weak changes, plus the "two equally good places means music" rule.
3. **Pauses inside a clip cut it short.** Fix: only the two outer edges are sharpened.

## Captions (for training later, not needed for matching)

- YouTube: 41 of 80 videos have original Arabic auto-captions. Many Shorts have none.
- TikTok: 0 of 29 gave captions through yt-dlp. They may exist in the app, but they aren't downloadable this way.
- So for the words, plan on Whisper for TikTok and Instagram, and for many Shorts.

## To tune before the full run

- Join pieces of one moment when the clipper inserted up to 5 s of extra material (now 2 s). That would turn the 2 "teasers" into clips.
- Official Shorts are often 25–29 s. Decide whether 25 s is enough for the dataset.
- The 2.5-minute "trailer zone" assumes every episode opens with a montage. Check this on the other podcasts.
- Instagram fan reels need a signed-in search. TikTok video search needs a login too.

## How to run

```
cd data_collection
python -m yt_dlp -f "wa[format_note*=original]/wa[format_note*=Default]/wa" -o "cache/episodes/%(id)s.%(ext)s" --write-info-json -a episodes_podcast360.txt
python match.py index cache/episodes
python search_clips.py queries_podcast360.txt cache/search_youtube.json
python fetch_clips.py clips_podcast360.json cache/clips
python run_test.py cache/episodes cache/clips results_podcast360.json
python spotcheck.py results_podcast360.json cache/episodes
```

Tools: yt-dlp, FFmpeg, numpy and scipy, all free. yt-dlp is the only new install. The `cache/` folder (audio) is git-ignored.

**An examiner might ask:** "How do you know a match isn't luck?" Answer: random audio agrees on 50% ± 1.2% of bits, and a kept clip has dozens of 4 s chunks, all at 64–95% agreement and all at the same time shift. The chance of that happening by accident is effectively zero, and a second independent test (spectral envelope, or the episode's captions) confirmed all 33.
