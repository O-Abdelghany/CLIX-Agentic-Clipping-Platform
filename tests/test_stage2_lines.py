"""Step 2: text lines for Pass 1 and Pass 2, and the token estimate."""

import subprocess
import sys
import unittest
from pathlib import Path

from app.schemas.stage1 import Event
from app.stage2.lines import (estimate_tokens, event_marker, pass1_text, pass2_lines,
                              short_line)
from app.stage2.prep import load_stage1
from tests.helpers import FIXTURE_EPISODE

ROOT = Path(__file__).parent.parent


class LinesTests(unittest.TestCase):
    def setUp(self):
        self.data, report = load_stage1(FIXTURE_EPISODE)
        self.assertTrue(report.ok)

    def test_short_line(self):
        self.assertEqual(short_line(self.data.sentences[2]), "S0003|SPK2|وبعدين الـ startup دي قفلت")

    def test_short_line_newline(self):
        s = self.data.sentences[0].model_copy(update={"text": "line one\nline | two"})
        line = short_line(s)
        self.assertNotIn("\n", line)
        self.assertEqual(line.split("|", 2), ["S0001", "SPK1", "line one line | two"])

    def test_pass1_text_all_sentences(self):
        lines = pass1_text(self.data).split("\n")
        self.assertEqual(len(lines), 6)
        self.assertTrue(lines[5].startswith("S0006|SPK2|"))

    def test_event_marker_formats(self):
        e = self.data.events
        self.assertEqual(event_marker(e[0]), "[E0001 laughter: SPK1]")
        self.assertEqual(event_marker(e[1]), "[E0002 silence 2.0s]")
        self.assertEqual(event_marker(e[2]), "[E0003 music 1.5s]")

    def test_pass2_lines_markers_and_context(self):
        lines = pass2_lines(self.data, "S0004", "S0005", context=1)
        self.assertEqual(lines, [
            "(context) S0003|SPK2|وبعدين الـ startup دي قفلت  [E0001 laughter: SPK1] [E0002 silence 2.0s]",
            "S0004|SPK1|One motorbike for all of Cairo?",
            "S0005|SPK2|Honestly? الفلوس خلصت في أربع شهور",
            "(context) S0006|SPK2|كل طلب كان بيخسرنا فلوس  [E0003 music 1.5s]",
        ])

    def test_context_stops_at_episode_edges(self):
        lines = pass2_lines(self.data, "S0001", "S0006", context=3)
        self.assertEqual(len(lines), 6)
        self.assertFalse(any(l.startswith("(context)") for l in lines))

    def test_event_before_first_sentence(self):
        early = Event(event_id="E0000", type="music", start=0.0, end=0.4, speaker_id=None,
                      confidence=None)
        self.data.events.insert(0, early)
        lines = pass2_lines(self.data, "S0001", "S0001", context=0)
        self.assertEqual(lines, ["S0001|SPK1|So what were you doing before this company?  [E0000 music 0.4s]"])

    def test_unknown_range_id(self):
        with self.assertRaisesRegex(ValueError, "S9999"):
            pass2_lines(self.data, "S0001", "S9999")

    def test_range_start_after_end(self):
        with self.assertRaisesRegex(ValueError, "S0005"):
            pass2_lines(self.data, "S0005", "S0004")

    def test_estimate_tokens(self):
        self.assertEqual(estimate_tokens(""), 0)
        self.assertEqual(estimate_tokens("abcd"), 2)
        self.assertEqual(estimate_tokens("abcdef"), 3)  # 2 characters per token

    def test_cli_prints_estimate(self):
        r = subprocess.run([sys.executable, "-m", "app.stage2.lines", str(FIXTURE_EPISODE)],
                           cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("6 sentences", r.stdout)
        self.assertIn("estimated", r.stdout)


if __name__ == "__main__":
    unittest.main()
