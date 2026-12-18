"""Read the Stage 1 output of one section (stdlib only; does not import the team's app/ code).

Expected layout (one folder per section from sections.csv):
    <stage1_root>/<section_id>/stage1/episode.json, transcript.json, speakers.json, voice.json, events.json

Clock: Stage 1 is run on the downloaded section audio, so by default its times start at 0
at the section start (cfg "stage1_clock": "section"). We add the section start to get
episode time. If Stage 1 was run on the whole episode instead, set "stage1_clock": "episode".
"""
import json
import os

from dataset_builder.labels import overlap


def _read(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class SectionStage1:
    def __init__(self, folder, offset):
        self.folder = folder
        self.offset = offset
        self.episode = _read(os.path.join(folder, "episode.json"), {})
        sh = lambda r: dict(r, start=r["start"] + offset, end=r["end"] + offset)
        timed = lambda rows: [r for r in rows if r.get("start") is not None and r.get("end") is not None]
        # Real Stage 1 can keep a sentence without times (e.g. a Whisper hallucination at the end): skip it.
        self.sentences = [sh(s) for s in timed(_read(os.path.join(folder, "transcript.json"), []))]
        self.events = [sh(e) for e in timed(_read(os.path.join(folder, "events.json"), []))]

    def stats(self, start, end):
        """Simple per-window checks (not model features): is there speech, how much, any laughs."""
        sents = [s for s in self.sentences if start <= (s["start"] + s["end"]) / 2 < end]
        words = sum(1 for s in self.sentences for w in s.get("words", [])
                    if w.get("start") is not None and start <= w["start"] + self.offset < end)
        speech = []
        for s in self.sentences:
            a, b = max(start, s["start"]), min(end, s["end"])
            if b > a:
                speech.append((a, b))
        speech.sort()
        covered, cur_a, cur_b = 0.0, None, None
        for a, b in speech:
            if cur_b is None or a > cur_b:
                if cur_b is not None:
                    covered += cur_b - cur_a
                cur_a, cur_b = a, b
            else:
                cur_b = max(cur_b, b)
        if cur_b is not None:
            covered += cur_b - cur_a
        laughs = sum(1 for e in self.events if e.get("type") == "laughter"
                     and overlap(start, end, e["start"], e["end"]) > 0)
        return {"n_sentences": len(sents), "n_words": words,
                "speech_s": round(covered, 1), "n_laughs": laughs}


def load_section(stage1_root, section, cfg):
    """Return SectionStage1 or None when this section has no Stage 1 output yet."""
    folder = os.path.join(stage1_root, section["section_id"], "stage1")
    if not os.path.exists(os.path.join(folder, "transcript.json")):
        return None
    offset = section["start"] if cfg["stage1_clock"] == "section" else 0.0
    return SectionStage1(folder, offset)
