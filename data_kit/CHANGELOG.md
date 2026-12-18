# Kit changelog

After updating the kit (`git pull`), run:

```
python collect.py upgrade my_config.json
```

It reads the list below and re-runs **only** the steps whose results were made by an older kit, on the data you already have. Nothing is downloaded again unless a version below says so. Your earlier spot-check yes/no answers are kept.

## 1.1 (2026-12-18)

- **Spot-check fix** (`kit/spotcheck.py`): the automatic audio check cut episode audio short at later timestamps, so `auto` was wrong for late moments. Re-run: **spotcheck**, then **package**. Matching itself did not change, so match results stay valid.
- **Engagement numbers** (`kit/engagement.py`): the share file now has views per day, like rate and views relative to the account's usual views. Re-run: **package**.
- **Versions:** every step now records which kit version made it (`output/<podcast>/state.json`), and `upgrade` uses that.
- **Adding episodes later:** list YouTube ids in `episode_ids` in my_config.json and run `episodes` again. Only the new ones are added; then fill their guests in queries.txt and continue the steps (finished work is skipped).
- Kit now lives in the team repo, folder `data_kit/`.

## 1.0 (2026-12-17)

First kit (sent as a zip).
