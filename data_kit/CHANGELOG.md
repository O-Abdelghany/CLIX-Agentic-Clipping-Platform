# Kit changelog

After updating the kit (`git pull`), run:

```
python collect.py upgrade my_config.json
```

It reads the list below and re-runs **only** the steps whose results were made by an older kit, on the data you already have. Nothing is downloaded again unless a version below says so. Your earlier spot-check yes/no answers are kept.

## 1.2 (2026-12-18)

- **New step `stage1`:** runs the team's Stage 1 (`python -m app.run`) on every **whole** episode that has at least one matched clip, and writes `stage1_out/<episode_id>/stage1/`. It forces Arabic (`--language ar`, because `auto` sometimes translated Arabic speech into English), passes the speaker count when the config gives one, skips finished episodes, and logs the time per episode in `stage1_out/stage1_log.jsonl`. Needs your **own** free Groq key and Hugging Face token in the team repo's `.env` (README, "Stage 1"). Re-run: nothing; just run the new step after `match`.

## 1.1 (2026-12-18)

- **Spot-check fix** (`kit/spotcheck.py`): the automatic audio check cut episode audio short at later timestamps, so `auto` was wrong for late moments. Re-run: **spotcheck**, then **package**. Matching itself did not change, so match results stay valid.
- **Engagement numbers** (`kit/engagement.py`): the share file now has views per day, like rate and views relative to the account's usual views. Re-run: **package**.
- **Versions:** every step now records which kit version made it (`output/<podcast>/state.json`), and `upgrade` uses that.
- **Adding episodes later:** list YouTube ids in `episode_ids` in my_config.json and run `episodes` again. Only the new ones are added; then fill their guests in queries.txt and continue the steps (finished work is skipped).
- Kit now lives in the team repo, folder `data_kit/`.

## 1.0 (2026-12-17)

First kit (sent as a zip).
