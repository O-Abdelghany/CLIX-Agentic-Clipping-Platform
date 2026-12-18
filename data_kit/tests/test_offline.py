"""Offline end-to-end test on fake audio (no internet): match -> spotcheck -> package -> merge.

Run from the kit folder:  python -m unittest tests.test_offline -v
Needs ffmpeg, numpy, scipy. Takes about a minute.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np
from scipy.io import wavfile

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KIT)
import collect  # noqa: E402
import merge  # noqa: E402

SR = 16000


def load(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return json.load(f)


def fake_speech(seconds, seed):
    """Tones whose loudness jumps every 80 ms, plus noise: enough structure for fingerprints."""
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    out = np.zeros(n, np.float32)
    seg = int(0.08 * SR)
    for f in rng.uniform(300, 3000, 24):
        env = np.repeat(rng.random(n // seg + 1) ** 3, seg)[:n]
        out += (env * np.sin(2 * np.pi * f * t)).astype(np.float32)
    out += 0.05 * rng.standard_normal(n).astype(np.float32)
    return out / np.abs(out).max() * 0.8


def write_m4a(path, x, gain=1.0):
    wav = path + ".wav"
    wavfile.write(wav, SR, (x * gain * 32767).astype(np.int16))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", wav, "-c:a", "aac", "-b:a", "64k", path], check=True)
    os.remove(wav)


class OfflineRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.ep1, cls.ep2 = fake_speech(480, 1), fake_speech(480, 2)
        cls.cfgs = []
        for person in ("omar", "sara"):
            base = os.path.join(cls.tmp, person)
            cfg = {"person": person, "podcasts": [{"slug": "testpod", "name": "Test", "channel_url": "https://x",
                                                    "show_names": ["test"]}]}
            os.makedirs(base)
            with open(os.path.join(base, "my_config.json"), "w") as f:
                json.dump(cfg, f)
            ed = os.path.join(base, "cache", "testpod", "episodes")
            cd = os.path.join(base, "cache", "testpod", "clips")
            od = os.path.join(base, "output", "testpod")
            for d in (ed, cd, od):
                os.makedirs(d)
            write_m4a(os.path.join(ed, "EP1.m4a"), cls.ep1)
            write_m4a(os.path.join(ed, "EP2.m4a"), cls.ep2)
            clips = {
                "clip": np.concatenate([cls.ep1[200 * SR:260 * SR]]),                       # one 60 s piece
                "trailer": cls.ep2[30 * SR:70 * SR],                                         # episode opening
                "nomatch": fake_speech(45, 99),                                              # other show
                "compilation": np.concatenate([cls.ep1[300 * SR:340 * SR], cls.ep2[400 * SR:440 * SR]]),
            }
            meta = []
            for name, x in clips.items():
                write_m4a(os.path.join(cd, f"tiktok_{name}.m4a"), x, gain=0.6)
                with open(os.path.join(cd, f"tiktok_{name}.info.json"), "w") as f:
                    json.dump({"view_count": 1000, "like_count": 50, "upload_date": "20261201"}, f)
                meta.append({"url": f"https://www.tiktok.com/@acc_{person}/video/{name}", "platform": "tiktok",
                             "source": "fan", "account": f"acc_{person}", "file": f"tiktok_{name}.m4a",
                             "views": 1000, "likes": 10, "comments": 1, "upload_date": "20261201"})
            meta.append({"url": "https://www.tiktok.com/@x/video/gone", "platform": "tiktok", "error": "404"})
            with open(os.path.join(od, "clips_meta.json"), "w") as f:
                json.dump(meta, f)
            with open(os.path.join(od, "episodes.json"), "w") as f:
                json.dump([{"id": "EP1", "use": True, "kind": "top"}, {"id": "EP2", "use": True, "kind": "normal"}], f)
            cls.cfgs.append(os.path.join(base, "my_config.json"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_pipeline(self):
        import match
        for c in self.cfgs:
            match.index_episodes(os.path.join(os.path.dirname(c), "cache", "testpod", "episodes"))
            collect.main(["match", c])
            collect.main(["spotcheck", c])
            collect.main(["package", c])
        res = load(self.tmp, "omar", "output", "testpod", "results.json")
        status = {r["url"].rsplit("/", 1)[-1]: r["status"] for r in res["clips"]}
        self.assertEqual(status["clip"], "clip")
        self.assertEqual(status["trailer"], "episode_trailer")
        self.assertEqual(status["nomatch"], "no_match")
        self.assertEqual(status["compilation"], "compilation")
        self.assertEqual(status["gone"], "download_failed")
        kept = [r for r in res["clips"] if r["status"] == "clip"][0]["kept"][0]
        self.assertEqual(kept["ep"], "EP1")
        self.assertAlmostEqual(kept["ep_start"], 200, delta=1.0)
        self.assertAlmostEqual(kept["ep_end"], 260, delta=1.0)
        self.assertEqual(len(res["moments"]), 3)        # clip + two compilation pieces
        spot = load(self.tmp, "omar", "output", "testpod", "spotcheck.json")
        self.assertEqual(len(spot), 3)
        self.assertTrue(all(r["auto_corr"] > 0.5 for r in spot))
        # merge: both people sent the same podcast with the same moments -> still 3 moments, 2 uploaders each
        share = os.path.join(self.tmp, "received")
        os.makedirs(share)
        for person in ("omar", "sara"):
            shutil.copy(os.path.join(self.tmp, person, "output", "share", f"{person}__testpod.json"), share)
        out = os.path.join(self.tmp, "merged")
        merge.main(share, out)
        ms = load(out, "moments.json")["moments"]
        self.assertEqual(len(ms), 3)
        self.assertTrue(all(m["n_uploaders"] == 2 and m["people"] == ["omar", "sara"] for m in ms))
        # upgrade from an old (1.0) kit: no state file, a human answer in spotcheck.md
        od = os.path.join(self.tmp, "omar", "output", "testpod")
        os.remove(os.path.join(od, "state.json"))
        md = open(os.path.join(od, "spotcheck.md"), encoding="utf-8").read().splitlines()
        i = next(k for k, l in enumerate(md) if l.startswith("| 1 |"))
        md[i] = md[i].rstrip()[:-1].rstrip() + " yes |"
        with open(os.path.join(od, "spotcheck.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(md))
        cfg = self.cfgs[0]
        st = collect.read_state(collect.load_config(cfg), collect.load_config(cfg)["podcasts"][0])
        self.assertEqual(st["steps"]["match"], "1.0")
        self.assertEqual(collect.outdated_steps(collect.load_config(cfg), collect.load_config(cfg)["podcasts"][0]),
                         ["spotcheck", "package"])
        collect.main(["upgrade", cfg])
        self.assertIn(" yes |", [l for l in open(os.path.join(od, "spotcheck.md"), encoding="utf-8")
                                 if l.startswith("| 1 |")][0])
        st = load(od, "state.json")
        self.assertEqual(st["steps"]["spotcheck"], collect.KIT_VERSION)
        self.assertEqual(st["steps"]["match"], "1.0")
        self.assertEqual(collect.outdated_steps(collect.load_config(cfg), collect.load_config(cfg)["podcasts"][0]), [])
        pkg = load(share, "omar__testpod.json")
        self.assertEqual(len(pkg["engagement"]), 4)
        self.assertEqual(pkg["engagement"][0]["like_rate"], 0.05)
        self.assertNotIn("file", pkg["clips"][0])


class Helpers(unittest.TestCase):
    def test_urls(self):
        self.assertEqual(collect.canonical("https://www.youtube.com/shorts/abc_DEF-1"),
                         "https://www.youtube.com/watch?v=abc_DEF-1")
        self.assertEqual(collect.canonical("https://www.instagram.com/reels/XYZ/?igsh=1"),
                         "https://www.instagram.com/reel/XYZ/")
        self.assertEqual(collect.video_key("https://www.tiktok.com/@a.b/video/7719?lang=ar"), "7719")

    def test_guest_guess_and_queries(self):
        p = {"show_names": ["مع كامل احتياطي"], "hosts": ["عبد العاطي"]}
        self.assertEqual(collect.guess_guest("الزئبق | محمد إيشا | مع كامل احتياطي", p), "محمد إيشا")
        qs = collect.expand_queries(p, ["محمد إيشا", "Mohamed Eisha"])
        self.assertIn("محمد إيشا مع كامل احتياطي", qs)
        self.assertIn("Mohamed Eisha عبد العاطي", qs)

    def test_queries_file(self):
        d = tempfile.mkdtemp()
        q = os.path.join(d, "q.txt")
        with open(q, "w", encoding="utf-8") as f:
            f.write("# comment\nabc | Ali ; علي \n\nbad line\n")
        self.assertEqual(collect.read_queries(q), [("abc", ["Ali", "علي"])])
        shutil.rmtree(d)


class FindSteps(unittest.TestCase):
    """episodes + find-clips with yt-dlp replaced by fake answers."""

    def test_episodes_and_find(self):
        d = tempfile.mkdtemp()
        cfg = {"person": "omar", "podcasts": [{
            "slug": "kamel", "name": "Kamel", "channel_url": "https://www.youtube.com/@show",
            "show_names": ["مع كامل احتياطي"], "hosts": ["عبد العاطي"], "top_episodes": 3, "normal_episodes": 2,
            "accounts": [{"url": "https://www.tiktok.com/@multi", "source": "multi", "keywords": ["كامل"]},
                         {"url": "https://www.youtube.com/@show/shorts", "platform": "youtube", "source": "official"}],
            "manual_urls_file": "manual.txt"}]}
        with open(os.path.join(d, "c.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False)
        with open(os.path.join(d, "shared_fan_accounts.txt"), "w", encoding="utf-8") as f:
            f.write("# general pages\nhttps://www.tiktok.com/@generalpage | many shows\n"
                    "https://www.tiktok.com/@multi | duplicate of a config account\n"
                    "https://www.instagram.com/general_ig | skipped\n")
        with open(os.path.join(d, "manual.txt"), "w", encoding="utf-8") as f:
            f.write("https://www.instagram.com/reel/AAA/?igsh=x | fan | some_fan\n# note\n"
                    "https://www.tiktok.com/@clipper.eg/video/999?is_from_webapp=1\n"
                    "## fan insta_fan\nhttps://www.instagram.com/insta_fan/reel/BBB/\n")
        vids = [{"id": f"E{i}", "title": f"موضوع {i} | ضيف {i} | مع كامل احتياطي", "duration": 4000,
                 "view_count": 1000 * (30 - i)} for i in range(30)] + [{"id": "SHORT", "duration": 50, "view_count": 10**9}]

        def fake(cfg_, url, platform=None, extra=()):
            if url.endswith("/videos"):
                return {"entries": vids}
            if url.startswith("ytsearch"):
                return {"entries": [{"id": "E0", "duration": 4000}, {"id": "S1", "duration": 90, "channel": "fanyt"},
                                    {"id": "LONG", "duration": 3000}]}
            if "generalpage" in url:
                return {"entries": [{"id": "g1", "url": "https://www.tiktok.com/@generalpage/video/g1", "duration": 70,
                                     "description": "ضيف 1 كلام جامد"},
                                    {"id": "g2", "url": "https://www.tiktok.com/@generalpage/video/g2", "duration": 70,
                                     "description": "ABtalks moment"}]}
            if "tiktok" in url:
                return {"entries": [{"id": "1", "url": "https://www.tiktok.com/@multi/video/1", "duration": 60,
                                     "description": "مع كامل احتياطي #fyp"},
                                    {"id": "2", "url": "https://www.tiktok.com/@multi/video/2", "duration": 60,
                                     "description": "other show"}]}
            return {"entries": [{"id": "SH1", "url": "https://www.youtube.com/shorts/SH1", "duration": 40}]}
        old, collect.ytdlp_json = collect.ytdlp_json, fake
        old_sleep, collect.time.sleep = collect.time.sleep, lambda s: None
        try:
            collect.main(["episodes", os.path.join(d, "c.json")])
            eps = json.load(open(os.path.join(d, "output", "kamel", "episodes.json"), encoding="utf-8"))
            self.assertEqual([e["id"] for e in eps if e["kind"] == "top"], ["E0", "E1", "E2"])
            self.assertEqual(sum(e["kind"] == "normal" for e in eps), 2)
            self.assertFalse(any(e["id"] == "SHORT" for e in eps))
            q = open(os.path.join(d, "output", "kamel", "queries.txt"), encoding="utf-8").read()
            self.assertIn("E1 | ضيف 1", q)
            collect.main(["find-clips", os.path.join(d, "c.json")])
            urls = {c["url"]: c for c in json.load(open(os.path.join(d, "output", "kamel", "candidates.json"),
                                                         encoding="utf-8"))}
            self.assertEqual(set(urls), {"https://www.youtube.com/watch?v=S1", "https://www.tiktok.com/@multi/video/1",
                                         "https://www.youtube.com/watch?v=SH1", "https://www.instagram.com/reel/AAA/",
                                         "https://www.tiktok.com/@clipper.eg/video/999",
                                         "https://www.instagram.com/reel/BBB/",
                                         "https://www.tiktok.com/@generalpage/video/g1"})
            self.assertEqual(urls["https://www.tiktok.com/@generalpage/video/g1"]["source"], "multi")
            self.assertEqual(urls["https://www.tiktok.com/@clipper.eg/video/999"]["account"], "clipper.eg")
            self.assertEqual(urls["https://www.instagram.com/reel/BBB/"]["account"], "insta_fan")
            self.assertEqual(urls["https://www.instagram.com/reel/BBB/"]["source"], "fan")
            cfg["podcasts"][0]["episode_ids"] = ["NEWEP"]          # add an episode later
            with open(os.path.join(d, "c.json"), "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False)
            collect.main(["episodes", os.path.join(d, "c.json")])
            eps2 = json.load(open(os.path.join(d, "output", "kamel", "episodes.json"), encoding="utf-8"))
            self.assertEqual(len(eps2), len(eps) + 1)
            self.assertEqual([e["id"] for e in eps2[:len(eps)]], [e["id"] for e in eps])
            self.assertIn("NEWEP | ", open(os.path.join(d, "output", "kamel", "queries.txt"), encoding="utf-8").read())
            collect.main(["search-links", os.path.join(d, "c.json")])
            page = open(os.path.join(d, "output", "kamel", "search_links.html"), encoding="utf-8").read()
            self.assertIn("https://www.tiktok.com/search/video?q=", page)
            self.assertIn("allow pasting", page)
            self.assertIn("tiktok.com/search/user?q=", page)
            self.assertEqual(urls["https://www.instagram.com/reel/AAA/"]["source"], "fan")
            self.assertEqual(urls["https://www.tiktok.com/@multi/video/1"]["source"], "multi")
        finally:
            collect.ytdlp_json, collect.time.sleep = old, old_sleep
            shutil.rmtree(d)


if __name__ == "__main__":
    unittest.main()
