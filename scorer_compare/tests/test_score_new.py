"""Scoring a NEW episode (no labels) with a saved scorer, so architecture 1 runs on any episode.
Offline: fake Stage 1, a tiny real trained head with a pre-filled embedding cache, fake LLM calls.
    python -m unittest discover -s scorer_compare/tests -t .
"""
import csv
import os
import shutil
import tempfile
import unittest

import numpy as np

from scorer_compare import trained as T
from scorer_compare.score_new import score_new_episode
from scorer_compare.stage1_windows import windows
from scorer_compare.tests.test_compare import fake_stage1


def read_csv(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


class ScoreNewEpisodeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.ep = os.path.join(self.tmp, "new_ep")
        fake_stage1(self.ep)
        self.wins = windows("ep1", self.ep)  # the id in stage1/episode.json
        self.cfg = {"out": os.path.join(self.tmp, "runs"), "backbone": "fake/encoder",
                    "llm_block_s": 300, "llm_context_s": 60}

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def save_trained_model(self, dim=8):
        rng = np.random.default_rng(0)
        names = T.feature_names({"x": self.wins})
        num = rng.normal(size=(40, len(names))).astype(np.float32)
        emb = rng.normal(size=(40, dim)).astype(np.float32)
        y = np.array([0, 1] * 20)
        head = T.Head(True, True, pca_dim=4, C=1.0).fit(num, emb, y, np.ones(40))
        T.save(head, os.path.join(self.cfg["out"], "model", "scorer_trained.pkl"),
               {"backbone": "fake/encoder", "features": names})
        # the encoder is never loaded: the new episode's embeddings are already in its cache
        cache = os.path.join(self.ep, "stage3", "scorer", "cache", "emb")
        os.makedirs(os.path.dirname(T._cache_path(cache, "fake/encoder", "ep1")), exist_ok=True)
        np.save(T._cache_path(cache, "fake/encoder", "ep1"),
                rng.normal(size=(len(self.wins), dim)).astype(np.float32))

    def test_trained_scores_every_window_into_the_episode_folder(self):
        self.save_trained_model()
        path = score_new_episode(self.ep, "trained", self.cfg)
        self.assertEqual(path, os.path.join(self.ep, "stage3", "scorer", "trained_scores.csv"))
        rows = read_csv(path)
        self.assertEqual(len(rows), len(self.wins))
        self.assertEqual({r["ep"] for r in rows}, {"ep1"})
        self.assertEqual((float(rows[1]["start"]), float(rows[1]["end"])), (15.0, 75.0))
        self.assertTrue(all(0.0 <= float(r["score"]) <= 1.0 for r in rows))

    def test_trained_without_a_saved_model_says_what_to_run(self):
        with self.assertRaises(SystemExit) as ctx:
            score_new_episode(self.ep, "trained", self.cfg)
        self.assertIn("retrain", str(ctx.exception))

    def test_trained_refuses_a_model_made_with_other_window_numbers(self):
        self.save_trained_model()
        path = os.path.join(self.cfg["out"], "model", "scorer_trained.pkl")
        head, meta = T.load(path)
        T.save(head, path, {**meta, "features": meta["features"][:-1]})
        with self.assertRaises(SystemExit):
            score_new_episode(self.ep, "trained", self.cfg)

    def test_zeroshot_uses_the_llm_with_no_labels(self):
        from scorer_compare import llm_scorer as L
        asked = []

        def fake_call(prompt):
            asked.append(prompt)
            return L.BlockScores(scores=[])

        path = score_new_episode(self.ep, "zeroshot", self.cfg, llm_call=fake_call)
        self.assertTrue(asked)
        self.assertEqual(len(read_csv(path)), len(self.wins))
        self.assertTrue(path.endswith("zeroshot_scores.csv"))

    def test_episode_id_is_the_one_stage3_reads(self):
        # app.builder.run.load_episode takes the id from stage1/episode.json, so the CSV must too
        from app.builder.run import load_episode
        self.save_trained_model()
        rows = read_csv(score_new_episode(self.ep, "trained", self.cfg))
        self.assertEqual(rows[0]["ep"], load_episode(self.ep).episode_id)


if __name__ == "__main__":
    unittest.main()
