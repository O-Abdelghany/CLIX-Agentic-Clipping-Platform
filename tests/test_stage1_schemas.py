import json
import unittest
from pathlib import Path

from pydantic import ValidationError

from app.schemas.stage1 import Episode, Event, Sentence, Turn, VoiceFile

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_001" / "stage1"


def read(name):
    return json.loads((FIXTURE / name).read_text(encoding="utf-8"))


class Stage1SchemaTests(unittest.TestCase):
    def test_fixture_parses(self):
        Episode.model_validate(read("episode.json"))
        sentences = [Sentence.model_validate(s) for s in read("transcript.json")]
        [Turn.model_validate(t) for t in read("speakers.json")]
        VoiceFile.model_validate(read("voice.json"))
        [Event.model_validate(e) for e in read("events.json")]
        untimed = [w for w in sentences[2].words if w.text == "startup"][0]
        self.assertIsNone(untimed.start)
        self.assertIsNone(untimed.end)

    def test_missing_required_field_rejected(self):
        record = read("transcript.json")[0]
        del record["text"]
        with self.assertRaises(ValidationError):
            Sentence.model_validate(record)

    def test_confidence_key_required_but_may_be_null(self):
        turn = read("speakers.json")[1]
        self.assertIsNone(Turn.model_validate(turn).confidence)
        del turn["confidence"]
        with self.assertRaises(ValidationError):
            Turn.model_validate(turn)


if __name__ == "__main__":
    unittest.main()
