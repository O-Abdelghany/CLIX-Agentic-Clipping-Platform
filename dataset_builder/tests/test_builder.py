"""Run from the CLIX Code folder:  python -m unittest discover -s dataset_builder/tests -t ."""
import csv
import json
import os
import shutil
import tempfile
import unittest

from dataset_builder.build import build, make_plan
from dataset_builder.config import load_config
from dataset_builder.fake_stage1 import write_fake_stage1
from dataset_builder.inputs import load_replay, load_results, rel_views_from_clips
from dataset_builder.labels import label_window, moment_weight, window_starts
from dataset_builder.sections import plan_sections
from dataset_builder.split import split_episodes

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DC = os.path.join(ROOT, "data_collection")


def M(ep, start, end, podcast="p", n=1, rel=None):
    return {"moment_id": f"{podcast}_{ep}_{int(start)}", "podcast": podcast, "ep": ep, "start": start,
            "end": end, "n_uploaders": n, "platforms": ["tiktok"], "uploads": [], "rel_views": rel}


class LabelTests(unittest.TestCase):
    def setUp(self):
        self.cfg = load_config()

    def test_grid_is_shared_and_inside_section(self):
        self.assertEqual(window_starts(10.0, 100.0, 60.0, 15.0), [15.0, 30.0])
        self.assertEqual(window_starts(0.0, 59.0, 60.0, 15.0), [])

    def test_long_clip_window_inside_is_positive(self):
        m = M("e", 100, 220)
        self.assertEqual(label_window(120, 180, [m], [], self.cfg)[0], 1)

    def test_short_clip_fully_inside_window_is_positive(self):
        m = M("e", 100, 140)                        # 40 s clip, window holds all of it
        self.assertEqual(label_window(90, 150, [m], [], self.cfg)[0], 1)

    def test_partial_overlap_is_dropped(self):
        m = M("e", 100, 220)
        label, reason, *_ = label_window(70, 130, [m], [], self.cfg)   # 30 s of 60 inside
        self.assertIsNone(label)
        self.assertEqual(reason, "partial")

    def test_no_touch_is_negative_and_touching_edge_is_not(self):
        m = M("e", 100, 220)
        self.assertEqual(label_window(30, 90, [m], [], self.cfg)[0], 0)
        self.assertEqual(label_window(40, 100, [m], [], self.cfg)[0], 0)  # ends exactly at clip start
        cfg = dict(self.cfg, neg_margin_s=10.0)
        self.assertEqual(label_window(40, 100, [m], [], cfg)[1], "partial")

    def test_negative_on_replay_peak_is_dropped_but_positive_is_kept(self):
        peaks = [(500.0, 560.0)]
        self.assertEqual(label_window(510, 570, [], peaks, self.cfg)[1], "replay_peak")
        self.assertEqual(label_window(555, 615, [], peaks, self.cfg)[0], 0)   # only 5 s on the peak
        m = M("e", 500, 600)
        self.assertEqual(label_window(510, 570, [m], peaks, self.cfg)[0], 1)

    def test_weights(self):
        self.assertEqual(moment_weight(M("e", 0, 60), self.cfg), 1.0)
        self.assertEqual(moment_weight(M("e", 0, 60, n=3), self.cfg), 1.5)
        self.assertEqual(moment_weight(M("e", 0, 60, n=20), self.cfg), 2.0)          # capped
        self.assertEqual(moment_weight(M("e", 0, 60, rel=0.05), self.cfg), 0.5)      # far below account
        self.assertEqual(moment_weight(M("e", 0, 60, rel=3.0), self.cfg), 1.25)
        self.assertEqual(moment_weight(M("e", 0, 60, rel=None), self.cfg), 1.0)      # unknown: no change


class SectionTests(unittest.TestCase):
    """The "mixed" fallback (sections around clips + random sections)."""

    def setUp(self):
        self.cfg = dict(load_config(), stage1_scope="mixed")
        self.eps = {("p", "e1"): {"duration": 7200.0}, ("p", "e2"): {"duration": 3000.0}}

    def test_sections_merge_clamp_and_random_do_not_overlap(self):
        ms = [M("e1", 1000, 1060), M("e1", 1300, 1400), M("e1", 6000, 6050), M("e2", 100, 160)]
        secs, stats = plan_sections(self.eps, ms, self.cfg)
        clip = [s for s in secs if s["kind"] == "clip"]
        self.assertEqual(len([s for s in clip if s["ep"] == "e1"]), 2)          # 1000 & 1300 merged
        e2 = [s for s in clip if s["ep"] == "e2"][0]
        self.assertEqual((e2["start"], e2["end"]), (0.0, 900.0))                 # clamped at 0
        for ep in ("e1", "e2"):
            spans = sorted((s["start"], s["end"]) for s in secs if s["ep"] == ep)
            for (a0, a1), (b0, b1) in zip(spans, spans[1:]):
                self.assertLessEqual(a1, b0)
            for s in secs:
                self.assertLessEqual(s["end"], self.eps[("p", s["ep"])]["duration"])
        rnd = [s for s in secs if s["kind"] == "random"]
        self.assertTrue(rnd)
        for r in rnd:
            for c in clip:
                if c["ep"] == r["ep"]:
                    gap = max(c["start"] - r["end"], r["start"] - c["end"])
                    self.assertGreaterEqual(gap, self.cfg["random_min_gap_s"] - 1e-6)
        self.assertGreater(stats["p/e1"]["random_placed_s"], 0)

    def test_dense_episode_becomes_one_whole_section(self):
        eps = {("p", "d"): {"duration": 2000.0}}
        ms = [M("d", 300, 360), M("d", 1000, 1060), M("d", 1700, 1760)]
        secs, stats = plan_sections(eps, ms, self.cfg)
        self.assertEqual([(s["kind"], s["start"], s["end"]) for s in secs], [("whole", 0.0, 2000.0)])
        self.assertTrue(stats["p/d"]["whole"])

    def test_plan_is_reproducible(self):
        ms = [M("e1", 1000, 1060), M("e2", 100, 160)]
        a, _ = plan_sections(self.eps, ms, self.cfg)
        b, _ = plan_sections(self.eps, ms, self.cfg)
        self.assertEqual(a, b)


class WholeDefaultTests(unittest.TestCase):
    def test_default_runs_every_episode_whole_named_by_episode(self):
        cfg = load_config()
        self.assertEqual(cfg["stage1_scope"], "whole")
        eps = {("p", "e1"): {"duration": 7200.0}, ("p", "e2"): {"duration": None}}
        secs, _ = plan_sections(eps, [M("e1", 1000, 1060), M("e2", 100, 160)], cfg)
        e1 = [s for s in secs if s["ep"] == "e1"]
        self.assertEqual([(s["section_id"], s["kind"], s["start"], s["end"]) for s in e1],
                         [("e1", "whole", 0.0, 7200.0)])
        e2 = [s for s in secs if s["ep"] == "e2"]          # unknown duration: falls back to a clip section
        self.assertEqual([s["kind"] for s in e2], ["clip"])


class SplitTests(unittest.TestCase):
    def test_split_by_episode_per_podcast_and_stable(self):
        cfg = load_config()
        keys = [("a", f"e{i}") for i in range(20)] + [("b", f"x{i}") for i in range(4)] + [("c", "only")]
        s = split_episodes(keys, cfg)
        self.assertEqual(len(s), 25)
        for pod in ("a", "b"):
            parts = {v for k, v in s.items() if k.startswith(pod + "/")}
            self.assertEqual(parts, {"train", "val", "test"})
        self.assertEqual(s["c/only"], "train")
        s2 = split_episodes(keys + [("a", "new")], cfg, previous=s)
        for k, v in s.items():
            self.assertEqual(s2[k], v)                       # old episodes keep their split


class EndToEndSynthetic(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.cfg = load_config()

    def _plan(self):
        eps = {("p", f"e{i}"): {"duration": 3600.0} for i in range(4)}
        ms = [M(f"e{i}", 1200 + 50 * i, 1290 + 50 * i, n=1 + i) for i in range(4)]
        ms.append(M("e0", 2500, 2540))
        plan, _ = make_plan(eps, ms, self.cfg, os.path.join(self.tmp, "plan"))
        return plan

    def test_table_has_no_leak_and_right_clock(self):
        plan = self._plan()
        s1 = os.path.join(self.tmp, "s1")
        write_fake_stage1(plan, s1)
        rows, dropped, summary = build(plan, s1, os.path.join(self.tmp, "out"), {}, self.cfg)
        with open(os.path.join(self.tmp, "out", "windows.csv"), encoding="utf-8-sig") as f:
            table = list(csv.DictReader(f))
        self.assertEqual(len(table), len(rows))
        # one split per episode
        per_ep = {}
        for r in table:
            per_ep.setdefault(r["ep"], set()).add(r["split"])
        self.assertTrue(all(len(v) == 1 for v in per_ep.values()))
        # every moment has positives; positives carry a weight; negatives are nearby or random
        self.assertEqual({r["moment_id"] for r in table if r["label"] == "1"},
                         {m["moment_id"] for m in plan["moments"]})
        self.assertEqual({r["neg_kind"] for r in table if r["label"] == "0"}, {"nearby", "random"})
        # nearby = within nearby_s of a moment, random = farther away
        for r in table:
            if r["label"] == "0":
                ms = [m for m in plan["moments"] if m["ep"] == r["ep"]]
                gap = min(max(m["start"] - float(r["end"]), float(r["start"]) - m["end"]) for m in ms)
                self.assertEqual(r["neg_kind"], "nearby" if gap <= self.cfg["nearby_s"] else "random")
        # section clock + offset = episode clock, and Stage 1 stats come from the right place
        for r in table:
            sec = next(s for s in plan["sections"] if s["section_id"] == r["section_id"])
            self.assertAlmostEqual(float(r["sec_start"]) + sec["start"], float(r["start"]))
            self.assertGreater(int(r["n_words"]), 0)
        # no window appears twice
        self.assertEqual(len({r["window_id"] for r in table}), len(table))

    def test_mixed_fallback_end_to_end(self):
        self.cfg = dict(self.cfg, stage1_scope="mixed")
        self.test_table_has_no_leak_and_right_clock()

    def test_missing_stage1_is_reported_not_crashing(self):
        plan = self._plan()
        s1 = os.path.join(self.tmp, "s1")
        write_fake_stage1(plan, s1, only={plan["sections"][0]["section_id"]})
        rows, _, summary = build(plan, s1, os.path.join(self.tmp, "out"), {}, self.cfg)
        self.assertIn("missing Stage 1: %d" % (len(plan["sections"]) - 1), summary)
        self.assertTrue(rows)

    def test_arabic_survives(self):
        plan = self._plan()
        plan["moments"][0]["moment_id"] = "مع_كامل_e0_1200"
        s1 = os.path.join(self.tmp, "s1")
        write_fake_stage1(plan, s1)
        build(plan, s1, os.path.join(self.tmp, "out"), {}, self.cfg)
        with open(os.path.join(self.tmp, "out", "windows.csv"), encoding="utf-8-sig") as f:
            self.assertIn("مع_كامل_e0_1200", f.read())
        with open(os.path.join(s1, plan["sections"][0]["section_id"], "stage1", "transcript.json"),
                  encoding="utf-8") as f:
            self.assertNotIn("\\u", f.read())

    def test_replay_folder_reader(self):
        d = os.path.join(self.tmp, "hm")
        os.makedirs(d)
        with open(os.path.join(d, "e1.json"), "w", encoding="utf-8") as f:
            json.dump({"video_id": "e1", "available": True,
                       "bins": [{"start": 0, "end": 36, "value": 0.1}, {"start": 36, "end": 72, "value": 1.0}]}, f)
        with open(os.path.join(d, "e2.json"), "w", encoding="utf-8") as f:
            json.dump({"video_id": "e2", "available": False, "bins": []}, f)
        with open(os.path.join(d, "summary.json"), "w", encoding="utf-8") as f:
            json.dump({}, f)
        r = load_replay(d)
        self.assertEqual(list(r), ["e1"])
        self.assertEqual(r["e1"][1], (36.0, 72.0, 1.0))

    def test_rel_views(self):
        clips = [{"url": f"u{i}", "platform": "tiktok", "account": "a", "views": v}
                 for i, v in enumerate([100, 100, 100, 100, 100, 10])]
        rel = rel_views_from_clips(clips, 5)
        self.assertEqual(rel["u0"], 1.0)
        self.assertEqual(rel["u5"], 0.1)
        self.assertIsNone(rel_views_from_clips(clips[:3], 5)["u0"])


@unittest.skipUnless(os.path.exists(os.path.join(DC, "results_kamel.json")), "Ma3 Kamel results not here")
class RealKamelWithFakeStage1(unittest.TestCase):
    """Real matched clips from the Ma3 Kamel run; Stage 1 output is fake (correct format, dummy words)."""

    def test_kamel(self):
        cfg = load_config()
        eps, ms = load_results(os.path.join(DC, "results_kamel.json"), "kamel",
                               os.path.join(DC, "full", "episodes.json"),
                               os.path.join(DC, "results_kamel_engagement.json"))
        self.assertEqual(len(ms), 206)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        plan, summary = make_plan(eps, ms, cfg, os.path.join(tmp, "plan"))
        self.assertEqual(summary["episodes_without_duration"], 0)
        s1 = os.path.join(tmp, "s1")
        write_fake_stage1(plan, s1)
        replay_dir = os.path.join(ROOT, "replay", "heatmaps")
        rows, dropped, text = build(plan, s1, os.path.join(tmp, "out"),
                                    load_replay(replay_dir if os.path.isdir(replay_dir) else None), cfg)
        pos = {r["moment_id"] for r in rows if r["label"] == 1}
        self.assertEqual(len(pos), 206)                        # every real moment got positives
        splits = {r["split"] for r in rows}
        self.assertEqual(splits, {"train", "val", "test"})
        print("\n" + text)


if __name__ == "__main__":
    unittest.main()


class UntimedSentenceTest(unittest.TestCase):
    def test_sentence_without_times_is_skipped(self):
        from dataset_builder.stage1 import SectionStage1
        d = tempfile.mkdtemp()
        try:
            rows = [{"sentence_id": "S0001", "start": 1.0, "end": 3.0, "text": "اهلا",
                     "words": [{"text": "اهلا", "start": 1.0, "end": 3.0}]},
                    {"sentence_id": "S0002", "start": None, "end": None, "text": "ترجمة", "words": []}]
            with open(os.path.join(d, "transcript.json"), "w", encoding="utf-8") as f:
                json.dump(rows, f, ensure_ascii=False)
            s1 = SectionStage1(d, 0.0)
            self.assertEqual([s["sentence_id"] for s in s1.sentences], ["S0001"])
            self.assertEqual(s1.stats(0, 60)["n_sentences"], 1)
        finally:
            shutil.rmtree(d)
