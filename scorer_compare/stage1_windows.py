"""Cut one episode's Stage 1 output into 60 s windows every 15 s, and describe each window.

Every scorer option (trained, few-shot LLM, zero-shot LLM) reads ONLY what this file gives:
- the window's sentences (id, speaker, text), for the text side,
- plain numbers measured by code (laughs, loudness, speed, turns ...), for the trained model.

The grid is the same as dataset_builder's: window starts are multiples of 15 s on the episode
clock, and every window lies fully inside the episode. Stdlib only.
"""
import json
import os
import statistics

QUESTION_MARKS = ("?", "؟")


def _read(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _timed(rows):
    return [r for r in rows if r.get("start") is not None and r.get("end") is not None]


def _overlap(a0, a1, b0, b1):
    return max(0.0, min(a1, b1) - max(a0, b0))


def grid(duration, window_s=60.0, step_s=15.0):
    out, t = [], 0.0
    while t + window_s <= duration + 1e-6:
        out.append(round(t, 3))
        t += step_s
    return out


class EpisodeStage1:
    """Stage 1 of one whole episode (episode clock)."""

    def __init__(self, folder):
        s1 = os.path.join(folder, "stage1") if os.path.isdir(os.path.join(folder, "stage1")) else folder
        self.episode = _read(os.path.join(s1, "episode.json"), {})
        self.sentences = _timed(_read(os.path.join(s1, "transcript.json"), []))
        self.turns = _timed(_read(os.path.join(s1, "speakers.json"), []))
        self.events = _timed(_read(os.path.join(s1, "events.json"), []))
        voice = _read(os.path.join(s1, "voice.json"), {})
        self.voice_points = _timed(voice.get("points", []))
        self.speaker_avg = voice.get("speaker_averages", {})
        ends = [r["end"] for r in self.sentences + self.turns]
        self.duration = float(self.episode.get("duration") or (max(ends) if ends else 0.0))

    def window_sentences(self, start, end):
        """Sentences whose middle falls inside the window (each sentence goes to the windows it mostly sits in)."""
        return [s for s in self.sentences if start <= (s["start"] + s["end"]) / 2 < end]

    def sentences_between(self, start, end):
        return [s for s in self.sentences if s["end"] > start and s["start"] < end]

    def features(self, start, end):
        """Numbers measured by code, for the trained model. No meaning, no model calls."""
        w = end - start
        sents = self.window_sentences(start, end)
        words = sum(len(s.get("words") or s["text"].split()) for s in sents)
        text = " ".join(s["text"] for s in sents)
        speech = sum(_overlap(start, end, s["start"], s["end"]) for s in sents)
        turns = [t for t in self.turns if _overlap(start, end, t["start"], t["end"]) > 0]
        changes = sum(1 for a, b in zip(sents, sents[1:]) if a.get("speaker_id") != b.get("speaker_id"))
        spk_time = {}
        for t in turns:
            spk_time[t["speaker_id"]] = spk_time.get(t["speaker_id"], 0.0) + _overlap(start, end, t["start"], t["end"])
        top_share = max(spk_time.values()) / sum(spk_time.values()) if spk_time and sum(spk_time.values()) else 0.0
        ev = {k: [e for e in self.events if e["type"] == k and _overlap(start, end, e["start"], e["end"]) > 0]
              for k in ("laughter", "music", "silence")}
        ev_s = {k: sum(_overlap(start, end, e["start"], e["end"]) for e in v) for k, v in ev.items()}
        laugh_conf = [e["confidence"] for e in ev["laughter"] if e.get("confidence") is not None]
        pts = [p for p in self.voice_points if _overlap(start, end, p["start"], p["end"]) > 0]

        def rel(key):  # value minus that speaker's episode average (so loud speakers don't dominate)
            vals = []
            for p in pts:
                avg = (self.speaker_avg.get(p.get("speaker_id")) or {}).get(key)
                if p.get(key) is not None and avg is not None:
                    vals.append(p[key] - avg)
            return vals

        loud, speed, pitch = rel("loudness"), rel("speaking_speed"), rel("pitch_variation")
        mean = lambda v: statistics.fmean(v) if v else 0.0  # noqa: E731
        return {
            "words": words, "words_per_s": words / w, "sentences": len(sents), "speech_frac": min(1.0, speech / w),
            "turns": len(turns), "speaker_changes": changes, "speakers": len(spk_time), "top_speaker_share": top_share,
            "questions": sum(text.count(q) for q in QUESTION_MARKS),
            "laughs": len(ev["laughter"]), "laugh_s": ev_s["laughter"], "laugh_conf_max": max(laugh_conf, default=0.0),
            "music_s": ev_s["music"], "silence_s": ev_s["silence"],
            "loud_mean": mean(loud), "loud_max": max(loud, default=0.0),
            "loud_std": statistics.pstdev(loud) if len(loud) > 1 else 0.0,
            "speed_mean": mean(speed), "pitch_mean": mean(pitch), "pitch_max": max(pitch, default=0.0),
            "position": start / self.duration if self.duration else 0.0,
        }


def windows(ep_id, folder, window_s=60.0, step_s=15.0):
    """All grid windows of one episode: [{ep, start, end, sentence_ids, text, features}]."""
    s1 = EpisodeStage1(folder)
    out = []
    for t in grid(s1.duration, window_s, step_s):
        end = t + window_s
        sents = s1.window_sentences(t, end)
        out.append({"ep": ep_id, "start": t, "end": end,
                    "sentence_ids": [s["sentence_id"] for s in sents],
                    "text": "\n".join(f"{s.get('speaker_id') or '?'}: {s['text']}" for s in sents),
                    "features": s1.features(t, end)})
    return out
