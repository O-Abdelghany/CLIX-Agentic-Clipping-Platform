"""Readable records of every model call: what went in (the prompt) and what came out (the answer).

    ask = RecordingAsk(call_model)        # use it exactly like call_model
    ...
    ask.save(folder / "model_calls.json")  # UTF-8, Arabic as text

So each stage's input and output can be read by a person, call by call.
"""

import json
from pathlib import Path


class RecordingAsk:
    def __init__(self, ask, label: str | None = None):
        self.ask = ask
        self.label = label
        self.calls: list[dict] = []

    def __call__(self, prompt, schema, system=None):
        entry = {"step": self.label, "schema": schema.__name__, "system": system, "prompt": prompt}
        try:
            answer = self.ask(prompt, schema, system=system)
        except Exception as exc:  # recorded, then raised again unchanged
            entry["error"] = f"{type(exc).__name__}: {exc}"
            self.calls.append(entry)
            raise
        entry["answer"] = answer.model_dump()
        self.calls.append(entry)
        return answer


def write_json(path: str | Path, obj) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
