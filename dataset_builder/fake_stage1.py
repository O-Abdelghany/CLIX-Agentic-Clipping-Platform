"""Write FAKE Stage 1 output for every section of a plan, in the real Stage 1 file format.
Only for testing the builder before real Stage 1 runs. Times are on the section clock.

Usage: python -m dataset_builder fake-stage1 --plan PLAN/plan.json --out STAGE1_ROOT
"""
import json
import os
import random

WORDS = ["والله", "يعني", "بص", "انا", "كنت", "فاكر", "الموضوع", "ده", "كان", "حلو", "جدا", "بجد"]


def write_fake_section(folder, section_id, duration, seed=0):
    rng = random.Random(seed)
    os.makedirs(folder, exist_ok=True)
    sents, turns, points, events = [], [], [], []
    t, i = 0.5, 0
    while t + 3.0 < duration:
        i += 1
        spk = "SPK1" if i % 3 else "SPK2"
        n = rng.randint(4, 9)
        words, wt = [], t
        for _ in range(n):
            words.append({"text": rng.choice(WORDS), "start": round(wt, 2), "end": round(wt + 0.35, 2),
                          "confidence": 0.9})
            wt += 0.4
        end = round(wt, 2)
        sents.append({"sentence_id": f"S{i:04d}", "speaker_id": spk, "start": round(t, 2), "end": end,
                      "text": " ".join(w["text"] for w in words), "language": "ar", "confidence": 0.9,
                      "words": words})
        turns.append({"turn_id": f"T{i:04d}", "speaker_id": spk, "start": round(t, 2), "end": end,
                      "confidence": None})
        t = end + rng.uniform(0.2, 1.5)
    for s in range(int(duration)):
        points.append({"speaker_id": "SPK1", "start": float(s), "end": float(s + 1),
                       "loudness": round(-21 + rng.uniform(-3, 3), 1), "speaking_speed": 2.5,
                       "pitch_variation": None if s % 7 == 0 else 2.0, "confidence": None})
    for k in range(int(duration // 120)):
        a = rng.uniform(0, duration - 3)
        events.append({"event_id": f"E{k + 1:04d}", "type": "laughter", "start": round(a, 2),
                       "end": round(a + 2, 2), "speaker_id": "SPK2", "confidence": 0.7})
    files = {
        "episode.json": {"episode_id": section_id, "duration": duration, "tools": {"transcription": "FAKE"},
                         "chunk_edges": []},
        "transcript.json": sents, "speakers.json": turns, "events.json": events,
        "voice.json": {"units": {"loudness": "dBFS", "speaking_speed": "words/second",
                                 "pitch_variation": "semitones"},
                       "speaker_averages": {"SPK1": {"loudness": -21.0, "speaking_speed": 2.5,
                                                     "pitch_variation": 2.0}},
                       "points": points},
    }
    for name, obj in files.items():
        with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)


def write_fake_stage1(plan, root, only=None):
    """only: optional set of section_ids (to simulate Stage 1 not done yet for the rest)."""
    for k, s in enumerate(plan["sections"]):
        if only is not None and s["section_id"] not in only:
            continue
        write_fake_section(os.path.join(root, s["section_id"], "stage1"), s["section_id"], s["duration"], seed=k)
