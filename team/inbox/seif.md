# Inbox: Seif

Tasks from ammar, newest first. Do them in order. Report in `team/reports/seif.md` (see `team/README.md`).

## 2026-12-18 — Stage 1 readiness check (do this AFTER the task below)

Next we run Stage 1 on **whole episodes**. Before that, check that Seif's PC and episode files are
ready. Don't run Stage 1 on the episodes yet; this is a check only.

**A. Episode audio** (for every episode in `data_kit/output/<podcast>/episodes.json` that is used):
1. The audio file is in `data_kit/cache/<podcast>/episodes/<id>.<ext>`, with `<id>.info.json` next to it.
2. **Original language, not AI-dubbed:** the info.json `format_note` / language must not say dubbed
   (the kit asks for the original track; old downloads may still be wrong).
3. **Full length, checked by decoding:** decode the whole file (`ffmpeg -v error -stats -i FILE -f null -`),
   read the last `time=` value, and compare it with the YouTube `duration` in episodes.json or the
   info.json. Don't trust `ffprobe`'s duration: it reports wrong lengths for these files.
   Flag a file as **broken** if decoding prints errors or the decoded length is more than 10 s short.
4. Write the check as a small temporary script **outside the repo** (don't commit it, don't edit the kit).
5. **Broken file:** with Seif's OK, delete that episode's audio, info.json and `.npy`, then run
   `python collect.py get-episodes my_config.json --podcast <slug>` (it downloads only missing
   episodes, original audio, and re-fingerprints). Check the new file again. Don't re-run `match`;
   list the re-downloaded episode ids in the report and ammar decides.

**B. Stage 1 setup** (repo root; Stage 1 = `python -m app.run`, see root `CLAUDE.md`, "Build order" 1b):
- Python packages from `requirements.txt` plus the optional Stage 1 ones (`faster-whisper`,
  `pyannote.audio`, `panns-inference`, `torch`). Ask before installing anything.
- GPU: does `torch.cuda.is_available()` say True? GPU name and memory.
- `.env` in the repo root has `GROQ_API_KEY` and `HF_TOKEN`: report only **set / not set**. Never
  print, copy or commit the values. (`HF_TOKEN` also needs the pyannote model terms accepted on Hugging Face.)
- Model weights: PANNs files (`app/stage1/sound_events.ensure_panns_files()`), pyannote and
  faster-whisper download on first use; note which are already present.
- FFmpeg works; Ollama installed and `ollama list` (for later stages; not needed for Stage 1).
- Free disk space on the drive with the repo and the cache.
- Optional, with Seif's OK: a 1-minute smoke test on one episode,
  `python -m app.run --file <episode audio> --id readiness_test --start 600 --length 60`, and report
  whether it finished and how long it took. Delete its output folder afterwards.

**Report** (in `team/reports/seif.md`, then push as `team/README.md` says): a short table per
podcast (episodes checked, OK, broken, re-downloaded ids) and a **ready / missing** list for B.

## 2026-12-18 — Move to the repo kit, upgrade, and send your results

You ran the old zip kit (v1.0) on ABtalks (Arabic episodes) and عقلية / Moneim. The kit now lives in this repo (`data_kit/`) and
is at v1.1 (`data_kit/CHANGELOG.md`: spot-check audio fix + engagement numbers).

1. **Move to the repo kit** (if not done yet): follow `data_kit/FOR_OMAR_AND_SEIF.md` part 2. Move
   (don't copy) `my_config.json`, `cookies`, `cache`, `output` and `manual_urls_*.txt` from the old
   kit folder into `data_kit/`, make the `.venv`, run `check`, then `upgrade`.
2. **Spot-check:** show Seif the new `output/<podcast>/spotcheck.md` for each podcast. His old yes/no
   answers should still be there. Any empty row: he listens and answers. Any "no": stop and report it.
3. **A podcast not finished yet?** Continue it with the kit's normal steps (`data_kit/CLAUDE.md`),
   including step 3b (at least 3 fan/clipper accounts, TikTok first).
4. **Send results:** for each finished podcast, copy `output/share/seif__<podcast>.json` into
   `team/results/`, write your report (episodes, kept clips, distinct moments, fan accounts,
   spot-check result, anything odd), and push on `team-seif` as `team/README.md` says.
