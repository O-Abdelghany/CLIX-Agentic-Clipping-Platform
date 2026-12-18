"""Settings. Defaults live in config.example.json; a user file only needs the keys it changes."""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def load_config(path=None):
    with open(os.path.join(HERE, "config.example.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    if path:
        with open(path, encoding="utf-8") as f:
            user = json.load(f)
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k] = {**cfg[k], **v}
            else:
                cfg[k] = v
    cfg.pop("_note", None)
    return cfg
