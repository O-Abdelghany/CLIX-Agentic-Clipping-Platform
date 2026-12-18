# Inbox: Seif

Tasks from ammar, newest first. Do them in order. Report in `team/reports/seif.md` (see `team/README.md`).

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
