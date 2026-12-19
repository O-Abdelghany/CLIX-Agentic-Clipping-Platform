"""Stage 7 review: decisions, adjusting start/end (re-plan + re-render), export, and the local page.
FFmpeg and downloads are faked."""

import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from app.review.review import decide, export_approved, review_items, shift_plan
from app.review.server import make_server, page_html, safe_file
from app.schemas.edit import Cue, EditPlan, Piece
from tests.test_edit_plan import EPISODE


def plan(clip_id="CLIP01", cold=False):
    pieces = []
    if cold:
        pieces.append(Piece(kind="cold_open", episode_start=30, episode_end=32, video_start=90,
                            video_end=92, out_start=0, out_end=2))
    off = 2.0 if cold else 0.0
    pieces.append(Piece(kind="main", episode_start=10, episode_end=42, video_start=70,
                        video_end=102, out_start=off, out_end=off + 32))
    return EditPlan(clip_id=clip_id, episode_id="ep", architecture="scorer", video="C:/v.mp4",
                    video_offset=60, layout="fit_blur", duration=off + 32, pieces=pieces,
                    captions=[Cue(start=0, end=1, text="x", direction="ltr")],
                    title="عنوان <b>")


def fake_ffmpeg(cmd, cwd):
    (Path(cwd) / cmd[-1]).write_bytes(b"0123456789")
    return 0, ""


def fake_download(url, start, end, dest):
    raise AssertionError("no download expected")


class ShiftTests(unittest.TestCase):
    def test_shifts_move_the_main_part_and_rebuild_captions(self):
        p = shift_plan(plan(), EPISODE, start_shift=-10.0, end_shift=8.0)
        main = p.pieces[-1]
        self.assertEqual((main.episode_start, main.episode_end), (0.0, 50.0))
        self.assertEqual((main.video_start, main.video_end), (60.0, 110.0))
        self.assertEqual(p.duration, 50.0)
        self.assertEqual(p.captions[0].text, "w1a w1b w1c w1d")
        self.assertEqual(p.title, "عنوان <b>")
        self.assertTrue(any("adjusted" in n for n in p.notes))

    def test_cold_open_stays_first_and_the_main_part_moves_after_it(self):
        p = shift_plan(plan(cold=True), EPISODE, start_shift=0.0, end_shift=-2.0)
        self.assertEqual([x.kind for x in p.pieces], ["cold_open", "main"])
        self.assertEqual((p.pieces[1].out_start, p.pieces[1].out_end), (2.0, 32.0))

    def test_the_start_never_goes_before_the_episode_or_past_the_end(self):
        p = shift_plan(plan(), EPISODE, start_shift=-60.0, end_shift=0.0)
        self.assertEqual(p.pieces[-1].episode_start, 0.0)
        with self.assertRaises(ValueError):
            shift_plan(plan(), EPISODE, start_shift=40.0, end_shift=0.0)


class EpisodeFolder:
    """An episode with Stage 1, two Stage 5 plans and their Stage 6 renders."""

    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ep = Path(self._tmp.name) / "ep"
        s1 = self.ep / "stage1"
        s1.mkdir(parents=True)
        (s1 / "episode.json").write_text(json.dumps({"episode_id": "ep", "duration": 100}))
        (s1 / "transcript.json").write_text(json.dumps([s.model_dump() for s in EPISODE]))
        s5, s6 = self.ep / "stage5" / "scorer", self.ep / "stage6" / "scorer"
        s5.mkdir(parents=True)
        s6.mkdir(parents=True)
        source = Path(self._tmp.name) / "source.mp4"  # the episode video (any bytes: FFmpeg is faked)
        source.write_bytes(b"video")
        rows = []
        for cid in ("CLIP01", "CLIP02"):
            (s5 / f"{cid}.json").write_text(plan(cid).model_copy(update={"video": str(source)})
                                            .model_dump_json(), encoding="utf-8")
            (s6 / f"{cid}.mp4").write_bytes(b"0123456789")
            rows.append({"clip_id": cid, "title": "عنوان <b>", "duration": 32, "status": "ok",
                         "file": f"{cid}.mp4"})
        (s5 / "index.json").write_text(json.dumps({"clips": [{"clip_id": r["clip_id"],
                                                              "file": r["file"].replace("mp4", "json")}
                                                             for r in rows]}))
        (s6 / "index.json").write_text(json.dumps({"clips": rows}))

    def cleanup(self):
        self._tmp.cleanup()


class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.f = EpisodeFolder()
        self.ep = self.f.ep

    def tearDown(self):
        self.f.cleanup()

    def test_items_start_undecided_and_point_at_the_stage6_video(self):
        items = review_items(self.ep, "scorer")
        self.assertEqual([i["clip_id"] for i in items], ["CLIP01", "CLIP02"])
        self.assertIsNone(items[0]["decision"])
        self.assertEqual(items[0]["video"], "stage6/scorer/CLIP01.mp4")

    def test_approve_and_reject_are_saved(self):
        decide(self.ep, "scorer", "CLIP01", "approve")
        decide(self.ep, "scorer", "CLIP02", "reject", note="boring")
        saved = json.loads((self.ep / "stage7/scorer/decisions.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["CLIP01"]["decision"], "approved")
        self.assertEqual(saved["CLIP02"]["note"], "boring")
        self.assertEqual([i["decision"] for i in review_items(self.ep, "scorer")],
                         ["approved", "rejected"])

    def test_adjust_renders_a_new_version_from_the_original_plan(self):
        d = decide(self.ep, "scorer", "CLIP01", "adjust", start_shift=-2.0, end_shift=1.0,
                   runner=fake_ffmpeg, downloader=fake_download)
        self.assertEqual(d["decision"], "adjusted")
        self.assertEqual(d["video"], "stage7/scorer/adjusted/CLIP01.mp4")
        adjusted = json.loads((self.ep / "stage7/scorer/adjusted/CLIP01.json").read_text(encoding="utf-8"))
        self.assertEqual(adjusted["pieces"][-1]["episode_start"], 8.0)
        # a second adjust is again measured from the original plan, not from the first adjust
        decide(self.ep, "scorer", "CLIP01", "adjust", start_shift=-4.0, end_shift=0.0,
               runner=fake_ffmpeg, downloader=fake_download)
        adjusted = json.loads((self.ep / "stage7/scorer/adjusted/CLIP01.json").read_text(encoding="utf-8"))
        self.assertEqual(adjusted["pieces"][-1]["episode_start"], 6.0)
        self.assertEqual(review_items(self.ep, "scorer")[0]["video"],
                         "stage7/scorer/adjusted/CLIP01.mp4")
        # the Stage 5 and Stage 6 files are never changed
        self.assertEqual(json.loads((self.ep / "stage5/scorer/CLIP01.json").read_text(
            encoding="utf-8"))["pieces"][-1]["episode_start"], 10.0)

    def test_approving_an_adjusted_clip_keeps_the_adjusted_video(self):
        decide(self.ep, "scorer", "CLIP01", "adjust", start_shift=-2.0, end_shift=0.0,
               runner=fake_ffmpeg, downloader=fake_download)
        d = decide(self.ep, "scorer", "CLIP01", "approve")
        self.assertEqual(d["video"], "stage7/scorer/adjusted/CLIP01.mp4")
        self.assertEqual(d["start_shift"], -2.0)

    def test_a_failed_adjust_render_is_reported_and_not_saved_as_adjusted(self):
        d = decide(self.ep, "scorer", "CLIP01", "adjust", start_shift=-2.0, end_shift=0.0,
                   runner=lambda cmd, cwd: (1, "boom"), downloader=fake_download)
        self.assertIn("boom", d["error"])
        self.assertIsNone(review_items(self.ep, "scorer")[0]["decision"])

    def test_unknown_clip_or_action_is_an_error(self):
        with self.assertRaises(ValueError):
            decide(self.ep, "scorer", "CLIP09", "approve")
        with self.assertRaises(ValueError):
            decide(self.ep, "scorer", "CLIP01", "publish")

    def test_export_copies_only_approved_videos_in_order_with_titles(self):
        decide(self.ep, "scorer", "CLIP02", "approve")
        decide(self.ep, "scorer", "CLIP01", "reject")
        result = export_approved(self.ep, "scorer")
        self.assertEqual(result["exported"], 1)
        final = self.ep / "stage7/scorer/final"
        self.assertTrue((final / "01_CLIP02.mp4").is_file())
        listing = json.loads((final / "list.json").read_text(encoding="utf-8"))
        self.assertEqual(listing["clips"][0]["title"], "عنوان <b>")


class PageTests(unittest.TestCase):
    def setUp(self):
        self.f = EpisodeFolder()
        self.ep = self.f.ep

    def tearDown(self):
        self.f.cleanup()

    def test_page_lists_each_clip_and_escapes_titles(self):
        html = page_html(review_items(self.ep, "scorer"), "scorer")
        self.assertIn("CLIP01", html)
        self.assertIn("عنوان &lt;b&gt;", html)
        self.assertNotIn("عنوان <b>", html)

    def test_only_rendered_videos_inside_the_episode_can_be_served(self):
        self.assertIsNotNone(safe_file(self.ep, "stage6/scorer/CLIP01.mp4"))
        self.assertIsNone(safe_file(self.ep, "stage1/transcript.json"))
        self.assertIsNone(safe_file(self.ep, "stage6/../stage1/transcript.json"))
        self.assertIsNone(safe_file(self.ep, "../../secret.mp4"))

    def test_local_server_serves_the_page_video_ranges_and_saves_a_decision(self):
        server = make_server(self.ep, "scorer", port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            self.assertIn("CLIP02", urllib.request.urlopen(base + "/").read().decode("utf-8"))
            req = urllib.request.Request(base + "/file?p=stage6/scorer/CLIP01.mp4",
                                         headers={"Range": "bytes=2-5"})
            with urllib.request.urlopen(req) as r:
                self.assertEqual((r.status, r.read()), (206, b"2345"))
            body = json.dumps({"clip_id": "CLIP02", "action": "approve"}).encode()
            req = urllib.request.Request(base + "/decide", data=body,
                                         headers={"Content-Type": "application/json"})
            self.assertEqual(json.loads(urllib.request.urlopen(req).read())["decision"], "approved")
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(review_items(self.ep, "scorer")[1]["decision"], "approved")


if __name__ == "__main__":
    unittest.main()
