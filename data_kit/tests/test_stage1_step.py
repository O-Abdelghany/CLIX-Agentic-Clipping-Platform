"""Offline test of the `stage1` step with a fake team repo (no keys, no internet, no models).

Run from the kit folder:  python -m unittest tests.test_stage1_step -v
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KIT)
import collect  # noqa: E402

# Fake `python -m app.run`: records its arguments and writes the 5 Stage 1 files (or fails for "bad").
FAKE_RUN = r'''
import argparse, json, os, sys
p = argparse.ArgumentParser()
for a in ("--file", "--id", "--out", "--language", "--speakers"):
    p.add_argument(a)
a = p.parse_args()
if a.id == "bad":
    sys.exit("boom")
d = os.path.join(a.out, a.id, "stage1")
os.makedirs(d, exist_ok=True)
for f in ("episode", "transcript", "speakers", "voice", "events"):
    json.dump({}, open(os.path.join(d, f + ".json"), "w"))
with open(os.path.join(a.out, "calls.jsonl"), "a") as f:
    f.write(json.dumps({**vars(a), "groq": os.environ.get("GROQ_API_KEY")}) + "\n")
'''


class Stage1Step(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(repo, "app"))
        open(os.path.join(repo, "app", "__init__.py"), "w").close()
        with open(os.path.join(repo, "app", "run.py"), "w") as f:
            f.write(FAKE_RUN)
        with open(os.path.join(repo, ".env"), "w") as f:
            f.write('GROQ_API_KEY="test-key"\nHF_TOKEN=x\n')
        audio = os.path.join(self.tmp, "eps")
        os.makedirs(audio)
        for ep in ("ep1", "ep2", "ep3", "bad"):
            open(os.path.join(audio, ep + ".m4a"), "w").close()
            open(os.path.join(audio, ep + ".info.json"), "w").close()
        res = {"moments": [{"ep": "ep1"}, {"ep": "ep1"}, {"ep": "ep2"}, {"ep": "bad"}, {"ep": "gone"}]}
        with open(os.path.join(self.tmp, "results_x.json"), "w") as f:
            json.dump(res, f)
        self.cfg_path = os.path.join(self.tmp, "cfg.json")
        with open(self.cfg_path, "w", encoding="utf-8") as f:
            json.dump({"person": "tester",
                       "stage1": {"root": "s1", "team_repo": "repo", "python": sys.executable},
                       "podcasts": [{"slug": "x", "channel_url": "https://youtube.com/@x", "episode_audio_dir": "eps",
                                     "results_file": "results_x.json", "speakers": 3,
                                     "speakers_by_episode": {"ep2": 2}}]}, f)
        self.root = os.path.join(self.tmp, "s1")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def calls(self):
        with open(os.path.join(self.root, "calls.jsonl")) as f:
            return [json.loads(l) for l in f]

    def log(self):
        with open(os.path.join(self.root, "stage1_log.jsonl"), encoding="utf-8") as f:
            return [json.loads(l) for l in f]

    def test_runs_matched_episodes_only_and_resumes(self):
        collect.main(["stage1", self.cfg_path])
        calls = {c["id"]: c for c in self.calls()}
        self.assertEqual(set(calls), {"ep1", "ep2"})            # ep3 has no moment, "bad" failed, "gone" has no audio
        self.assertEqual(calls["ep1"]["language"], "ar")
        self.assertEqual(calls["ep1"]["speakers"], "3")
        self.assertEqual(calls["ep2"]["speakers"], "2")         # per-episode count wins
        self.assertEqual(calls["ep1"]["groq"], "test-key")      # key read from the team repo's .env
        self.assertTrue(collect.stage1_done(self.root, "ep1"))
        rows = {r["episode"]: r for r in self.log()}
        self.assertTrue(rows["ep1"]["ok"])
        self.assertFalse(rows["bad"]["ok"])
        self.assertIn("seconds", rows["ep1"])

        collect.main(["stage1", self.cfg_path])                 # second run: only the failed one again
        self.assertEqual(len(self.calls()), 2)
        self.assertEqual([r["episode"] for r in self.log()][3:], ["bad"])

    def test_which_all(self):
        cfg = json.load(open(self.cfg_path))
        cfg["stage1"]["which"] = "all"
        json.dump(cfg, open(self.cfg_path, "w"))
        collect.main(["stage1", self.cfg_path])
        self.assertEqual({c["id"] for c in self.calls()}, {"ep1", "ep2", "ep3"})

    def test_no_groq_key_stops(self):
        with open(os.path.join(self.tmp, "repo", ".env"), "w") as f:
            f.write("HF_TOKEN=x\n")
        env_backup = os.environ.pop("GROQ_API_KEY", None)
        try:
            with self.assertRaises(SystemExit):
                collect.main(["stage1", self.cfg_path])
        finally:
            if env_backup is not None:
                os.environ["GROQ_API_KEY"] = env_backup


if __name__ == "__main__":
    unittest.main()
