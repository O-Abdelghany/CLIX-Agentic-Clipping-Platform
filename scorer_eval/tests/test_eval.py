"""Run from the CLIX Code folder:  python -m unittest discover -s scorer_eval/tests -t ."""
import csv
import json
import os
import shutil
import tempfile
import unittest

from scorer_eval.cli import run
from scorer_eval.config import load_config
from scorer_eval.evaluate import Episode, evaluate, window_replay
from scorer_eval.metrics import auc, kendall_tau_b, pick_top, ranks, spearman

DUR = 1200.0  # fake 20-minute episode


def grid(dur=DUR, w=60.0, step=15.0):
    t, out = 0.0, []
    while t + w <= dur:
        out.append((t, t + w))
        t += step
    return out


def bins(peak=(600.0, 720.0), first=0.1, base=0.2, dur=DUR):
    """100 equal bins; value 1.0 inside `peak`, `base` elsewhere, `first` for bin 0."""
    size = dur / 100
    out = []
    for i in range(100):
        s, e = i * size, (i + 1) * size
        v = 1.0 if s >= peak[0] and e <= peak[1] else base
        out.append((s, e, first if i == 0 else v))
    return out


def moment(ep, s, e):
    return {"moment_id": f"{ep}_{int(s)}", "podcast": "p", "ep": ep, "start": s, "end": e,
            "n_uploaders": 1, "rel_views": None}


class MathTests(unittest.TestCase):
    def test_ranks_share_ties(self):
        self.assertEqual(ranks([10, 20, 20, 30]), [1.0, 2.5, 2.5, 4.0])

    def test_spearman(self):
        self.assertAlmostEqual(spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0)
        self.assertAlmostEqual(spearman([1, 2, 3, 4], [40, 30, 20, 10]), -1.0)
        self.assertIsNone(spearman([1, 2, 3], [5, 5, 5]))   # constant: undefined, not 0

    def test_kendall_hand_example(self):
        # pairs: 6; only (2,3) disagrees -> (5 - 1) / 6
        self.assertAlmostEqual(kendall_tau_b([1, 2, 3, 4], [1, 3, 2, 4]), 4 / 6)

    def test_auc(self):
        self.assertEqual(auc([0.9, 0.8], [0.1, 0.2]), 1.0)
        self.assertEqual(auc([0.1], [0.9]), 0.0)
        self.assertEqual(auc([0.5], [0.5]), 0.5)
        self.assertIsNone(auc([], [0.3]))

    def test_pick_top_gives_separate_picks(self):
        ws = [(0, 60, 0.9), (15, 75, 0.95), (30, 90, 0.8), (200, 260, 0.5), (400, 460, 0.6)]
        picks = pick_top(ws, 3)
        self.assertEqual([p[0] for p in picks], [15, 400, 200])   # 0 and 30 overlap the best pick


class EpisodeTests(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(load_config(), random_trials=200)
        self.wins = grid()
        self.b = bins()
        self.moments = [moment("e1", 300.0, 360.0)]

    def ep(self, labels=None, b="default"):
        b = self.b if b == "default" else b
        return Episode("e1", [(s, e, 0.0) for s, e in self.wins], self.moments, b, labels, self.cfg)

    def test_replay_oracle_is_perfect_and_beats_random(self):
        used = self.b[1:]
        scores = [window_replay(s, e, used) for s, e in self.wins]
        per_ep, model, rand = evaluate([self.ep()], {"e1": scores}, self.cfg)
        self.assertAlmostEqual(model["spearman"][0], 1.0)
        self.assertAlmostEqual(model["kendall"][0], 1.0)
        self.assertEqual(model["replay_hit@1"][0], 1.0)
        self.assertLess(rand["spearman"]["mean"], 0.2)
        self.assertLess(rand["replay_hit@1"]["beats_model"], 0.5)

    def test_clipper_oracle_finds_the_moment(self):
        scores = [1.0 if (s, e) == (300.0, 360.0) else 0.0 for s, e in self.wins]
        d = self.ep().metrics(scores)
        self.assertEqual(d["clip_hit@1"], 1.0)
        self.assertEqual(d["clip_recall@1"], 1.0)
        self.assertAlmostEqual(d["clip_precision@5"], 0.2)   # 1 hit out of 5 separate picks

    def test_inverted_scorer_is_bad(self):
        used = self.b[1:]
        scores = [-window_replay(s, e, used) for s, e in self.wins]
        d = self.ep().metrics(scores)
        self.assertLess(d["spearman"], -0.9)
        self.assertEqual(d["replay_hit@1"], 0.0)

    def test_inflated_first_bin_is_ignored(self):
        b = bins(first=1.0)                       # intro bin at the top of the graph
        scores = [1.0 if s == 0.0 else 0.0 for s, e in self.wins]   # model picks the intro
        self.assertEqual(self.ep(b=b).metrics(scores)["replay_hit@1"], 0.0)
        self.cfg["ignore_first_replay_bin"] = False
        self.assertEqual(self.ep(b=b).metrics(scores)["replay_hit@1"], 1.0)

    def test_no_replay_means_no_replay_metrics(self):
        d = Episode("e1", [(s, e, 0.0) for s, e in self.wins], self.moments, None, None, self.cfg) \
            .metrics([0.0] * len(self.wins))
        self.assertNotIn("spearman", d)
        self.assertIn("clip_hit@1", d)

    def test_random_auc_is_about_half(self):
        labels = [1 if s >= 300 and e <= 360 else (0 if e < 280 or s > 380 else None) for s, e in self.wins]
        _, _, rand = evaluate([self.ep(labels)], {"e1": [0.0] * len(self.wins)}, self.cfg)
        self.assertAlmostEqual(rand["label_auc"]["mean"], 0.5, delta=0.1)


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        plan = {"moments": [moment("e1", 300.0, 360.0), moment("e2", 120.0, 200.0), moment("e3", 60.0, 120.0)],
                "splits": {"p/e1": "test", "p/e2": "test", "p/e3": "train"}}
        self.plan = os.path.join(self.tmp, "plan.json")
        with open(self.plan, "w", encoding="utf-8") as f:
            json.dump(plan, f)
        self.replay = os.path.join(self.tmp, "heatmaps")
        os.makedirs(self.replay)
        with open(os.path.join(self.replay, "e1.json"), "w", encoding="utf-8") as f:
            json.dump({"video_id": "e1", "available": True,
                       "bins": [{"start": s, "end": e, "value": v} for s, e, v in bins()]}, f)
        self.scores = os.path.join(self.tmp, "c.csv")
        with open(self.scores, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["ep", "start", "end", "score"])
            for ep in ("e1", "e3"):                # e2 missing on purpose, e3 is train
                for s, e in grid():
                    w.writerow([ep, s, e, 1.0 if 600 <= s <= 660 else 0.1])

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_end_to_end(self):
        out = os.path.join(self.tmp, "out")
        cfg = dict(load_config(), random_trials=50)
        res = run({"C": self.scores}, self.plan, out, self.replay, split="test", cfg=cfg)
        self.assertEqual(res["episodes"], ["e1"])                  # train episode never used
        self.assertEqual(res["missing_scores"], {"C": ["e2"]})
        self.assertEqual(res["scorers"]["C"]["replay_hit@1"]["model"], 1.0)
        for name in ("report.md", "metrics.json", "per_episode.csv"):
            self.assertTrue(os.path.exists(os.path.join(out, name)))
        with open(os.path.join(out, "report.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("no scores for 1 episode", text)
        self.assertIn("smoke test", text)


if __name__ == "__main__":
    unittest.main()
