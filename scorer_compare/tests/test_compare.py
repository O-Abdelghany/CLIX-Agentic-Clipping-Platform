"""Offline tests: tiny fake Stage 1, fake model calls. Run:
    python -m unittest discover -s scorer_compare/tests -t .
(the trained-head test needs numpy + scikit-learn; it is skipped without them)."""
import json
import os
import shutil
import tempfile
import unittest

from scorer_compare import folds, llm_scorer as L
from scorer_compare.stage1_windows import EpisodeStage1, grid, windows


def fake_stage1(folder, duration=200.0):
    s1 = os.path.join(folder, "stage1")
    os.makedirs(s1)
    sents, turns = [], []
    t, i = 0.0, 1
    while t + 5 <= duration:
        spk = "SPK1" if i % 3 else "SPK2"
        sents.append({"sentence_id": f"S{i:04d}", "speaker_id": spk, "start": t, "end": t + 4,
                      "text": "ليه كده؟ funny" if i == 10 else "كلام عادي", "words": [{"text": "x"}] * 4})
        turns.append({"turn_id": f"T{i:04d}", "speaker_id": spk, "start": t, "end": t + 4})
        t += 5
        i += 1
    sents.append({"sentence_id": f"S{i:04d}", "speaker_id": "SPK1", "start": None, "end": None, "text": "ترجمة"})
    files = {
        "episode.json": {"episode_id": "ep1", "duration": duration},
        "transcript.json": sents, "speakers.json": turns,
        "events.json": [{"event_id": "E0001", "type": "laughter", "start": 47.0, "end": 49.0, "confidence": 0.3}],
        "voice.json": {"speaker_averages": {"SPK1": {"loudness": -20.0, "speaking_speed": 2.0, "pitch_variation": 1.0},
                                            "SPK2": {"loudness": -22.0, "speaking_speed": 2.5, "pitch_variation": 1.2}},
                       "points": [{"speaker_id": "SPK1", "start": float(s), "end": s + 1.0, "loudness": -15.0,
                                   "speaking_speed": 3.0, "pitch_variation": None} for s in range(int(duration))]},
    }
    for name, obj in files.items():
        with open(os.path.join(s1, name), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)


class Stage1WindowsTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        fake_stage1(os.path.join(self.d, "ep1"))

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_grid_matches_builder_rule(self):
        self.assertEqual(grid(100.0), [0.0, 15.0, 30.0])
        self.assertEqual(grid(59.0), [])

    def test_windows_text_and_features(self):
        ws = windows("ep1", os.path.join(self.d, "ep1"))
        self.assertEqual([w["start"] for w in ws], grid(200.0))
        w0 = ws[0]
        self.assertEqual(w0["sentence_ids"][0], "S0001")
        self.assertIn("SPK1: كلام عادي", w0["text"])           # Arabic kept as is
        self.assertNotIn("ترجمة", "".join(w["text"] for w in ws))  # untimed sentence skipped
        f = w0["features"]
        self.assertEqual(f["sentences"], 12)                   # middles at 2, 7, ..., 57
        self.assertEqual(f["laughs"], 1)
        self.assertEqual(f["questions"], 1)                    # Arabic question mark counted
        self.assertAlmostEqual(f["loud_mean"], 5.0)            # -15 vs speaker average -20
        self.assertEqual(ws[-1]["features"]["laughs"], 0)


class FoldsTest(unittest.TestCase):
    def test_every_episode_is_test_once_and_never_trains_on_itself(self):
        pos = {f"e{i}": n for i, n in enumerate([60, 30, 20, 10, 9, 8, 5, 5, 4, 3, 2, 0])}
        fs = folds.make_folds(pos, k=4, n_val=2)
        tests = [e for f in fs for e in f["test"]]
        self.assertEqual(sorted(tests), sorted(pos))
        for f in fs:
            self.assertFalse(set(f["test"]) & (set(f["train"]) | set(f["val"])))
            self.assertEqual(sorted(f["test"] + f["train"] + f["val"]), sorted(pos))
            self.assertEqual(len(f["val"]), 2)
        self.assertEqual(fs, folds.make_folds(pos, k=4, n_val=2))     # deterministic
        # the two clip-heavy episodes are not in the same fold
        self.assertNotEqual(*[i for i, f in enumerate(fs) for e in f["test"] if e in ("e0", "e1")])


class LLMScorerTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        fake_stage1(os.path.join(self.d, "ep1"))
        self.ws = windows("ep1", os.path.join(self.d, "ep1"))
        self.s1 = EpisodeStage1(os.path.join(self.d, "ep1"))

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_prompt_names_windows_by_sentence_ids(self):
        idx = L.blocks(self.ws, 60)[0]
        prompt, names = L.build_prompt(self.s1, self.ws, idx, 60)
        self.assertIn("W01: S0001 to S0012", prompt)
        self.assertIn("[laughter]", prompt)
        self.assertEqual(set(names), {f"W{i:02d}" for i in range(1, len(idx) + 1)})

    def test_bad_ids_ignored_and_skipped_windows_filled(self):
        idx = L.blocks(self.ws, 60)[0]                                 # 4 windows
        _, names = L.build_prompt(self.s1, self.ws, idx, 60)
        ans = L.BlockScores(scores=[L.WindowScore(window="W01", score=80), L.WindowScore(window="W09", score=5),
                                    L.WindowScore(window="W04", score=20)])
        got, missing = L.fill_scores(self.ws, idx, names, ans)
        self.assertEqual(got[idx[0]], 0.8)
        self.assertEqual(got[idx[1]], 0.8)                             # nearest scored neighbour
        self.assertEqual(got[idx[3]], 0.2)
        self.assertEqual(missing, 2)

    def test_score_episode_caches_and_resumes(self):
        calls = []

        def fake(prompt):
            calls.append(prompt)
            n = prompt.count("\nW")
            return L.BlockScores(scores=[L.WindowScore(window=f"W{i:02d}", score=50) for i in range(1, n + 2)])

        cache = os.path.join(self.d, "cache")
        s, missing, failed = L.score_episode("ep1", self.s1, self.ws, cache, 60, 30, call=fake, log=lambda m: None)
        self.assertEqual(len(s), len(self.ws))
        self.assertEqual((missing, failed), (0, 0))
        n = len(calls)
        s2, _, _ = L.score_episode("ep1", self.s1, self.ws, cache, 60, 30, call=fake, log=lambda m: None)
        self.assertEqual(len(calls), n)                                # second run reads the cache
        self.assertEqual(s, s2)

    def test_examples_come_only_from_given_episodes(self):
        wins = {"ep1": self.ws, "other": [dict(w, ep="other") for w in self.ws]}
        labels = {("ep1", w["start"]): (1, 1.0) for w in self.ws}
        labels.update({("other", w["start"]): (0, 1.0) for w in self.ws})
        ex = L.pick_examples(wins, labels, ["other"], 2, 2, 7)
        self.assertTrue(all(not chosen for _, chosen in ex))           # no ep1 positives leaked
        self.assertEqual(len(ex), 2)


class TrainedHeadTest(unittest.TestCase):
    def test_head_learns_a_simple_signal(self):
        try:
            import numpy as np
            from scorer_compare import trained as T
        except ImportError:
            self.skipTest("numpy/scikit-learn not installed")
        rng = np.random.default_rng(0)
        n = 400
        y = (rng.random(n) < 0.25).astype(int)
        num = rng.normal(size=(n, 3)).astype(np.float32)
        num[:, 0] += 2 * y                                             # laughs-like feature carries the label
        emb = rng.normal(size=(n, 16)).astype(np.float32)
        h = T.Head(pca_dim=8, C=1.0).fit(num, emb, y, np.ones(n))
        self.assertGreater(T.auc(y, h.score(num, emb)), 0.8)
        self.assertEqual(T.auc([1, 0], [0.5, 0.5]), 0.5)


if __name__ == "__main__":
    unittest.main()


class FineTunedLLMTest(unittest.TestCase):
    """Option 4 with a tiny fake 'LLM' (char tokens, a bag-of-characters model): no download, CPU, seconds."""

    def setUp(self):
        try:
            import torch
        except ImportError:
            self.skipTest("torch not installed")
        self.torch = torch

        class Tok:
            pad_id, yes_id, no_id = 0, 1, 2

            def encode(self, text):
                return [3 + ord(c) % 60 for c in text]

        class Out:
            def __init__(self, logits):
                self.logits = logits

        class Tiny(torch.nn.Module):
            def __init__(self):
                super().__init__()
                self.emb = torch.nn.Embedding(64, 16)
                self.out = torch.nn.Linear(16, 64)

            def forward(self, input_ids, attention_mask):
                m = attention_mask.unsqueeze(-1).float()
                h = (self.emb(input_ids) * m).sum(1) / m.sum(1)
                return Out(self.out(h).unsqueeze(1).expand(-1, input_ids.shape[1], -1))

        self.Tok, self.Tiny = Tok, Tiny

    def rows(self, n=80):
        return [("SPK1: zzzz zzzz zzzz" if i % 4 == 0 else "SPK1: kalam 3ady", int(i % 4 == 0), 1.0) for i in range(n)]

    def test_prompt_keeps_instruction_and_answer_when_cut(self):
        from scorer_compare import finetuned_llm as F
        tok = self.Tok()
        ids = F.prompt_ids(tok, "كلام " * 500, 300)
        self.assertEqual(len(ids), 300)
        self.assertEqual(ids[-len(tok.encode("\n\nAnswer:")):], tok.encode("\n\nAnswer:"))
        self.assertEqual(ids[:10], tok.encode(F.PROMPT)[:10])

    def test_balance_is_one_to_three(self):
        from scorer_compare import finetuned_llm as F
        rows = self.rows()
        ws = F.balanced_weights(rows)
        pos = sum(w for (_, y, _), w in zip(rows, ws) if y)
        neg = sum(w for (_, y, _), w in zip(rows, ws) if not y)
        self.assertAlmostEqual(pos * 3, neg, places=6)

    def test_training_learns_yes_no_and_scores_are_probabilities(self):
        from scorer_compare import finetuned_llm as F
        from scorer_compare.trained import auc
        self.torch.manual_seed(0)
        model, tok = self.Tiny(), self.Tok()
        rows = self.rows()
        hist = F.train(model, tok, rows, epochs=6, lr=0.05, batch_size=8, grad_accum=1, max_len=400,
                       val_rows=rows[:20], log=lambda m: None)
        self.assertEqual(len(hist), 6)
        s = F.score_texts(model, tok, [t for t, _, _ in rows], 400)
        self.assertTrue(all(0.0 <= v <= 1.0 for v in s))
        self.assertGreater(auc([y for _, y, _ in rows], s), 0.95)

    def test_cli_cross_validation_end_to_end(self):
        import csv as csvmod
        from scorer_compare import cli
        d = tempfile.mkdtemp()
        try:
            eps = ["a", "b", "c", "d"]
            os.makedirs(os.path.join(d, "table"))
            with open(os.path.join(d, "table", "windows.csv"), "w", encoding="utf-8", newline="") as f:
                w = csvmod.writer(f)
                w.writerow(["ep", "start", "label", "weight"])
                for ep in eps:
                    for i in range(12):
                        w.writerow([ep, i * 15, int(i % 4 == 0), 1.0])
            for ep in eps:
                cli._write_json(os.path.join(d, "windows", f"{ep}.json"),
                                [{"ep": ep, "start": i * 15.0, "end": i * 15.0 + 60,
                                  "text": "zzzz zzzz" if i % 4 == 0 else "kalam 3ady"} for i in range(12)])
            cli._write_json(os.path.join(d, "folds.json"), folds.make_folds({e: 3 for e in eps}, k=2, n_val=1))
            saved = {}
            cfg = dict(cli.load_config(), out=d, ft_epochs=2, ft_lr=0.05, ft_batch_size=8, ft_grad_accum=1,
                       ft_save=lambda m, path, meta: saved.update(path=path, meta=meta))
            cli.run_finetuned(cfg, backend=lambda adapter=None: (self.Tiny(), self.Tok(), "cpu"), log=lambda m: None)
            with open(os.path.join(d, "finetuned_scores.csv"), encoding="utf-8") as f:
                got = list(csvmod.DictReader(f))
            self.assertEqual(sorted({r["ep"] for r in got}), eps)        # every episode scored once, as a test episode
            self.assertEqual(len(got), 4 * 12)
            self.assertEqual(saved["meta"]["episodes"], eps)               # final adapter trained on all episodes
        finally:
            shutil.rmtree(d)
