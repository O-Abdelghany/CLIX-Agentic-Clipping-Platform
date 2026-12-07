import unittest

from app.stage2.prep import load_stage1
from tests.helpers import FixtureCopy


def checks(report, level="error"):
    return {(p.check, p.item_id) for p in report.problems if p.level == level}


class LoaderTests(unittest.TestCase):
    def setUp(self):
        self.fx = FixtureCopy()

    def tearDown(self):
        self.fx.cleanup()

    def test_valid_fixture_ok(self):
        data, report = load_stage1(self.fx.episode)
        self.assertTrue(report.ok, report.summary())
        self.assertEqual(len(data.sentences), 6)
        self.assertEqual(data.episode.episode_id, "synthetic_001")

    def test_accepts_stage1_folder_too(self):
        data, report = load_stage1(self.fx.stage1)
        self.assertTrue(report.ok, report.summary())

    def test_missing_file(self):
        (self.fx.stage1 / "events.json").unlink()
        data, report = load_stage1(self.fx.episode)
        self.assertIsNone(data)
        self.assertIn((1, "events.json"), checks(report))

    def test_invalid_json(self):
        (self.fx.stage1 / "speakers.json").write_text("[{oops", encoding="utf-8")
        data, report = load_stage1(self.fx.episode)
        self.assertIsNone(data)
        self.assertIn((1, "speakers.json"), checks(report))

    def test_missing_field(self):
        transcript = self.fx.read("transcript.json")
        del transcript[1]["text"]
        self.fx.write("transcript.json", transcript)
        data, report = load_stage1(self.fx.episode)
        self.assertIsNone(data)
        self.assertIn((2, "S0002"), checks(report))

    def test_all_file_problems_reported_together(self):
        (self.fx.stage1 / "events.json").unlink()
        turns = self.fx.read("speakers.json")
        del turns[0]["speaker_id"]
        self.fx.write("speakers.json", turns)
        _, report = load_stage1(self.fx.episode)
        self.assertIn((1, "events.json"), checks(report))
        self.assertIn((2, "T0001"), checks(report))

    def test_wrong_top_level_shape(self):
        self.fx.write("transcript.json", {"sentences": []})
        data, report = load_stage1(self.fx.episode)
        self.assertIsNone(data)
        self.assertIn((2, "transcript.json"), checks(report))

    def test_json_null_file(self):
        for name in ("transcript.json", "episode.json", "voice.json"):
            (self.fx.stage1 / name).write_text("null", encoding="utf-8")
        data, report = load_stage1(self.fx.episode)
        self.assertIsNone(data)
        for name in ("transcript.json", "episode.json", "voice.json"):
            self.assertIn((2, name), checks(report))

    def test_arabic_text_kept(self):
        original = self.fx.read("transcript.json")[1]["text"]
        raw = (self.fx.stage1 / "transcript.json").read_bytes()
        (self.fx.stage1 / "transcript.json").write_bytes(b"\xef\xbb\xbf" + raw)  # UTF-8 BOM
        data, report = load_stage1(self.fx.episode)
        self.assertTrue(report.ok, report.summary())
        self.assertEqual(data.sentences[1].text, original)


if __name__ == "__main__":
    unittest.main()
