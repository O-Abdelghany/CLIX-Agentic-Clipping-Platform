"""Test helpers: copy the synthetic Stage 1 fixture and edit one file."""

import json
import shutil
import tempfile
from pathlib import Path

FIXTURE_EPISODE = Path(__file__).parent / "fixtures" / "synthetic_001"


class FixtureCopy:
    """A temporary copy of the fixture episode. Use in setUp / tearDown."""

    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.episode = Path(self._tmp.name) / "synthetic_001"
        shutil.copytree(FIXTURE_EPISODE, self.episode)
        self.stage1 = self.episode / "stage1"

    def read(self, name):
        return json.loads((self.stage1 / name).read_text(encoding="utf-8"))

    def write(self, name, obj):
        (self.stage1 / name).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")

    def cleanup(self):
        self._tmp.cleanup()


def make_data(n_sentences=40, words_per_sentence=6, duration_per_sentence=4.0, events=(),
              speakers=("SPK1", "SPK2")):
    """A synthetic Stage1Data built in memory: sentence i is S0001.., alternating speakers,
    each lasting duration_per_sentence seconds with a 0.5 s gap. Voice points every second."""
    from app.schemas.stage1 import Episode, Event, Sentence, Turn, VoicePoint, VoiceFile
    from app.stage2.prep import Stage1Data

    sentences, turns, points = [], [], []
    t = 0.0
    for i in range(n_sentences):
        spk = speakers[i % len(speakers)]
        start, end = t, t + duration_per_sentence
        text = " ".join(f"w{i:03d}x{k}" for k in range(words_per_sentence))
        sentences.append(Sentence(sentence_id=f"S{i + 1:04d}", speaker_id=spk, start=start, end=end,
                                  text=text, language="en", confidence=0.9, words=[]))
        turns.append(Turn(turn_id=f"T{i + 1:04d}", speaker_id=spk, start=start, end=end,
                          confidence=None))
        s = start
        while s + 1 <= end:
            points.append(VoicePoint(speaker_id=spk, start=s, end=s + 1, loudness=-20.0 - (i % 5),
                                     speaking_speed=2.0 + (i % 3) * 0.5, pitch_variation=2.0,
                                     confidence=None))
            s += 1
        t = end + 0.5
    duration = t + 10
    ev = [Event(**e) for e in events]
    return Stage1Data(
        episode=Episode(episode_id="fake", duration=duration, tools={}, chunk_edges=[]),
        sentences=sentences, turns=turns,
        voice=VoiceFile(units={"loudness": "dBFS", "speaking_speed": "w/s",
                               "pitch_variation": "st"}, points=points),
        events=ev)


class FakeModel:
    """Stands in for app.llm.call_model. `replies` maps a schema name to a list of answers
    (dicts or callables taking the prompt). Records every prompt."""

    def __init__(self, replies):
        self.replies = {k: list(v) for k, v in replies.items()}
        self.prompts = []

    def __call__(self, prompt, schema, system=None):
        self.prompts.append((schema.__name__, prompt))
        queue = self.replies.get(schema.__name__)
        if not queue:
            raise AssertionError(f"no fake reply left for {schema.__name__}")
        reply = queue.pop(0)
        if callable(reply):
            reply = reply(prompt)
        if isinstance(reply, Exception):
            raise reply
        from app.llm import set_last_model
        set_last_model("fake/test-model")
        return schema.model_validate(reply)
