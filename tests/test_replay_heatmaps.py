import json
import tempfile
import unittest
from pathlib import Path

from replay.fetch_heatmaps import find_cached_info, heatmap_record, main


def fake_info(n=100, duration=1000.0, heatmap=True):
    bins = [{"start_time": i * duration / n, "end_time": (i + 1) * duration / n,
             "value": (i % 10) / 10} for i in range(n)] if heatmap else None
    return {"id": "abc", "title": "حلقة تجربة", "duration": duration,
            "view_count": 5, "heatmap": bins, "epoch": 1}


class HeatmapTests(unittest.TestCase):
    def test_record_with_heatmap(self):
        rec = heatmap_record(fake_info(), "abc", "cache")
        self.assertTrue(rec["available"])
        self.assertEqual(rec["n_bins"], 100)
        self.assertEqual(rec["bin_seconds"], 10.0)
        self.assertEqual(rec["bins"][1], {"start": 10.0, "end": 20.0, "value": 0.1})

    def test_record_without_heatmap(self):
        rec = heatmap_record(fake_info(heatmap=False), "abc", "yt-dlp")
        self.assertFalse(rec["available"])
        self.assertEqual(rec["bins"], [])
        self.assertIsNone(rec["bin_seconds"])

    def test_main_uses_cache_and_keeps_arabic(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache" / "sub"
            cache.mkdir(parents=True)
            (cache / "abc.info.json").write_text(json.dumps(fake_info(), ensure_ascii=False),
                                                 encoding="utf-8")
            self.assertEqual(find_cached_info("abc", [Path(tmp) / "cache"]), cache / "abc.info.json")
            out = Path(tmp) / "out"
            code = main(["abc", "--cache-dir", str(Path(tmp) / "cache"), "--out", str(out),
                         "--podcast", "test"])
            self.assertEqual(code, 0)
            rec = json.loads((out / "abc.json").read_text(encoding="utf-8"))
            self.assertEqual(rec["title"], "حلقة تجربة")
            summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
            self.assertTrue(summary["abc"]["available"])
            self.assertEqual(summary["abc"]["source"], "cache")


if __name__ == "__main__":
    unittest.main()
