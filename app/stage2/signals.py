"""Numbers from Stage 1 signals: energy and reaction strength. Plain code, no model.

Energy: each voice point gets a score = the average of its loudness and speaking speed,
each standardised against the same speaker's points over the whole episode. A moment's
energy is reported as percentiles against that speaker's own points ("94th percentile" =
livelier than 94% of that speaker's points), so a naturally quiet speaker is not penalised.

Reaction strength: percentile of a reaction event's length among the same speaker's events
of the same type. None when that speaker has fewer than MIN_EVENTS such events.
"""

from collections import defaultdict
from statistics import mean, pstdev

from app.schemas.stage2 import Energy
from app.stage2.prep import Stage1Data

MIN_EVENTS = 3


def percentile(values: list[float], x: float) -> float | None:
    """Midrank percentile of x within values (0-100). None for no values."""
    if not values:
        return None
    below = sum(1 for v in values if v < x)
    equal = sum(1 for v in values if v == x)
    return round(100.0 * (below + 0.5 * equal) / len(values), 1)


def _z(values: list[float]) -> list[float]:
    m, sd = mean(values), pstdev(values)
    return [0.0 if sd == 0 else (v - m) / sd for v in values]


class SignalIndex:
    """Pre-computes per-speaker scores once; then answers energy and strength questions."""

    def __init__(self, data: Stage1Data):
        self.sentences = data.sentences
        by_speaker = defaultdict(list)
        for p in data.voice.points:
            by_speaker[p.speaker_id].append(p)
        self.points = {}  # speaker -> list of (start, end, score)
        self.scores = {}  # speaker -> all scores
        for spk, pts in by_speaker.items():
            # A point needs both loudness and speed; missing measurements (null) are skipped.
            pts = [p for p in pts if p.loudness is not None and p.speaking_speed is not None]
            if not pts:
                continue
            loud, speed = _z([p.loudness for p in pts]), _z([p.speaking_speed for p in pts])
            scored = [(p.start, p.end, (a + b) / 2) for p, a, b in zip(pts, loud, speed)]
            self.points[spk] = scored
            self.scores[spk] = [s for _, _, s in scored]
        groups = defaultdict(list)
        for e in data.events:
            groups[(e.speaker_id, e.type)].append(e.end - e.start)
        self.events = {e.event_id: e for e in data.events}
        self.event_lengths = groups

    def main_speaker(self, start: float, end: float) -> str | None:
        talk = defaultdict(float)
        for s in self.sentences:
            overlap = min(s.end, end) - max(s.start, start)
            if overlap > 0:
                talk[s.speaker_id] += overlap
        return max(talk, key=talk.get) if talk else None

    def energy(self, start: float, end: float) -> Energy:
        speaker = self.main_speaker(start, end)
        inside = [(s, e, score) for s, e, score in self.points.get(speaker, [])
                  if s < end and e > start]
        if not inside:
            return Energy(speaker_id=speaker)
        all_scores = self.scores[speaker]
        peak = max(inside, key=lambda p: p[2])
        return Energy(speaker_id=speaker,
                      average_percentile=percentile(all_scores, mean(p[2] for p in inside)),
                      peak_percentile=percentile(all_scores, peak[2]),
                      peak_time=peak[0])

    def reaction_strength(self, event_id: str) -> float | None:
        e = self.events.get(event_id)
        if e is None:
            return None
        lengths = self.event_lengths[(e.speaker_id, e.type)]
        if len(lengths) < MIN_EVENTS:
            return None
        return percentile(lengths, e.end - e.start)
