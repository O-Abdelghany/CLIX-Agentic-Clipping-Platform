"""Checks 10-11 (chunk edges), Arabic normalization and the command line."""

import subprocess
import sys
import unittest
from pathlib import Path

from app.stage2.prep import load_stage1
from app.text import normalize
from tests.helpers import FixtureCopy

ROOT = Path(__file__).parent.parent


class EdgeCheckTests(unittest.TestCase):
    # The fixture has one chunk edge at 30.0 s.
    def setUp(self):
        self.fx = FixtureCopy()

    def tearDown(self):
        self.fx.cleanup()

    def found(self):
        data, report = load_stage1(self.fx.episode)
        self.assertTrue(report.ok, report.summary())
        return {(p.check, p.level, p.item_id) for p in report.problems}

    def _two_sentences_at_edge(self, first_text, second_text, speaker="SPK1"):
        sentences = self.fx.read("transcript.json")
        a = dict(sentences[3], sentence_id="S0004", speaker_id=speaker, start=27.0, end=30.0,
                 text=first_text, words=[])
        b = dict(sentences[3], sentence_id="S0004b", speaker_id=speaker, start=30.1, end=33.0,
                 text=second_text, words=[])
        sentences[3:4] = [a, b]
        self.fx.write("transcript.json", sentences)

    def test_repeated_sentence_at_edge(self):
        self._two_sentences_at_edge("One motorbike for all of Cairo?", "one motorbike, for all of Cairo")
        found = self.found()
        self.assertIn((10, "warning", "S0004b"), found)

    def test_repeated_arabic_sentence_at_edge(self):
        self._two_sentences_at_edge("وبعدين الـ startup دي قفلت", "وبعدين الـ startup دي قَفَلت.")
        self.assertIn((10, "warning", "S0004b"), self.found())

    def test_broken_sentence_at_edge(self):
        self._two_sentences_at_edge("One motorbike for", "all of Cairo?")
        self.assertIn((10, "warning", "S0004b"), self.found())

    def test_different_speakers_at_edge_ok(self):
        self._two_sentences_at_edge("One motorbike for", "all of Cairo?")
        s = self.fx.read("transcript.json")
        s[4]["speaker_id"] = "SPK2"
        self.fx.write("transcript.json", s)
        self.assertFalse([f for f in self.found() if f[0] == 10])

    def test_far_from_edge_ignored(self):
        self.assertFalse([f for f in self.found() if f[0] in (10, 11)])

    def test_split_event_at_edge(self):
        events = self.fx.read("events.json")
        events[1].update(type="laughter", speaker_id="SPK2", start=28.0, end=30.0)
        events.insert(2, {"event_id": "E0002b", "type": "laughter", "start": 30.05, "end": 31.0,
                          "speaker_id": "SPK2", "confidence": None})
        self.fx.write("events.json", events)
        self.assertIn((11, "warning", "E0002b"), self.found())


class NormalizeTests(unittest.TestCase):
    def test_normalize_arabic(self):
        self.assertEqual(normalize("قَفَلت!"), "قفلت")
        self.assertEqual(normalize("كـــريم"), "كريم")

    def test_normalize_english(self):
        self.assertEqual(normalize("  One,  MOTORBIKE? "), "one motorbike")


class CommandLineTests(unittest.TestCase):
    def run_cli(self, folder):
        return subprocess.run([sys.executable, "-m", "app.stage2.prep", str(folder)],
                              cwd=ROOT, capture_output=True, text=True, encoding="utf-8")

    def test_cli_exit_codes(self):
        fx = FixtureCopy()
        try:
            ok = self.run_cli(fx.episode)
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            self.assertIn("0 error(s)", ok.stdout)
            (fx.stage1 / "voice.json").unlink()
            bad = self.run_cli(fx.episode)
            self.assertEqual(bad.returncode, 1)
            self.assertIn("voice.json", bad.stdout)
        finally:
            fx.cleanup()

    def test_cli_prints_arabic_problem(self):
        # Check 7 messages quote the word; Arabic must print even on a Windows console.
        fx = FixtureCopy()
        try:
            s = fx.read("transcript.json")
            s[1]["words"][0]["end"] = 40.0
            fx.write("transcript.json", s)
            result = subprocess.run([sys.executable, "-m", "app.stage2.prep", str(fx.episode)],
                                    cwd=ROOT, capture_output=True,
                                    env={**__import__("os").environ, "PYTHONIOENCODING": "cp1252"})
            self.assertEqual(result.returncode, 1, result.stderr.decode("utf-8", "replace"))
            self.assertIn("في", result.stdout.decode("utf-8"))
        finally:
            fx.cleanup()


if __name__ == "__main__":
    unittest.main()
