"""Stage 6 render: caption file, FFmpeg command, source video, and a full run.
FFmpeg is faked except in one small real render (skipped when FFmpeg is not installed);
downloads are always faked."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from app.render.render import (ass_time, ffmpeg_command, make_ass, resolve_source)
from app.render.run import run_render
from app.schemas.edit import Cue, EditPlan, Piece


def plan(video="C:/v/ep.mp4", cold=False, layout="fit_blur", title="عنوان المقطع", captions=None):
    pieces = []
    if cold:
        pieces.append(Piece(kind="cold_open", episode_start=30, episode_end=32, video_start=90,
                            video_end=92, out_start=0, out_end=2))
    off = 2.0 if cold else 0.0
    pieces.append(Piece(kind="main", episode_start=10, episode_end=40, video_start=70,
                        video_end=100, out_start=off, out_end=off + 30))
    caps = captions if captions is not None else [
        Cue(start=0.0, end=1.5, text="أنا شايف إن الـ", direction="rtl"),
        Cue(start=1.5, end=2.0, text="startup {x}", direction="ltr")]
    return EditPlan(clip_id="CLIP01", episode_id="ep", architecture="scorer", video=video,
                    video_offset=60.0, layout=layout, duration=pieces[-1].out_end, pieces=pieces,
                    captions=caps, title=title)


class AssTests(unittest.TestCase):
    def test_time_format(self):
        self.assertEqual(ass_time(0), "0:00:00.00")
        self.assertEqual(ass_time(3725.456), "1:02:05.46")

    def test_one_dialogue_line_per_caption_plus_the_title(self):
        text = make_ass(plan())
        lines = [l for l in text.splitlines() if l.startswith("Dialogue:")]
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[0].startswith("Dialogue: 0,0:00:00.00,0:00:30.00,Title,"))
        self.assertIn("عنوان المقطع", lines[0])

    def test_arabic_text_is_unchanged_and_marked_right_to_left(self):
        line = [l for l in make_ass(plan()).splitlines() if "شايف" in l][0]
        self.assertTrue(line.endswith("\u200fأنا شايف إن الـ"))

    def test_left_to_right_captions_and_braces_are_safe(self):
        line = [l for l in make_ass(plan()).splitlines() if "startup" in l][0]
        self.assertTrue(line.endswith("\u200estartup \\{x\\}"))

    def test_no_title_means_no_title_line(self):
        self.assertNotIn(",Title,", make_ass(plan(title=None)))

    def test_canvas_is_9_by_16(self):
        text = make_ass(plan())
        self.assertIn("PlayResX: 1080", text)
        self.assertIn("PlayResY: 1920", text)


class CommandTests(unittest.TestCase):
    def test_each_piece_is_one_input_cut_at_its_video_time(self):
        cmd = ffmpeg_command(plan(cold=True), "src.mp4", base=0.0, ass_name="CLIP01.ass",
                             out_name="CLIP01.mp4")
        joined = " ".join(cmd)
        self.assertIn("-ss 90.000 -t 2.000 -i src.mp4", joined)
        self.assertIn("-ss 70.000 -t 30.000 -i src.mp4", joined)
        self.assertIn("concat=n=2:v=1:a=1", joined)
        self.assertEqual(cmd[-1], "CLIP01.mp4")

    def test_a_downloaded_section_shifts_the_cut_times(self):
        joined = " ".join(ffmpeg_command(plan(), "part.mp4", base=65.0, ass_name="a.ass",
                                         out_name="o.mp4"))
        self.assertIn("-ss 5.000 -t 30.000 -i part.mp4", joined)

    def test_fit_blur_and_center_crop_layouts(self):
        blur = " ".join(ffmpeg_command(plan(), "s.mp4", 0.0, "a.ass", "o.mp4"))
        self.assertIn("boxblur", blur)
        self.assertIn("overlay", blur)
        crop = " ".join(ffmpeg_command(plan(layout="center_crop"), "s.mp4", 0.0, "a.ass", "o.mp4"))
        self.assertNotIn("boxblur", crop)
        self.assertIn("crop=1080:1920", crop)
        for text in (blur, crop):
            self.assertIn("ass=a.ass", text)

    def test_unknown_layout_is_an_error(self):
        with self.assertRaises(ValueError):
            ffmpeg_command(plan(layout="zoom"), "s.mp4", 0.0, "a.ass", "o.mp4")


class SourceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_a_local_file_is_used_as_it_is(self):
        video = self.dir / "ep.mp4"
        video.write_bytes(b"x")
        self.assertEqual(resolve_source(plan(video=str(video)), self.dir), (str(video), 0.0))

    def test_a_missing_local_file_is_an_error(self):
        with self.assertRaises(FileNotFoundError):
            resolve_source(plan(video=str(self.dir / "nope.mp4")), self.dir)

    def test_a_url_downloads_only_the_clip_span_with_a_margin(self):
        asked = []

        def fake_download(url, start, end, dest):
            asked.append((url, start, end))
            Path(dest).write_bytes(b"x")
            return dest

        path, base = resolve_source(plan(video="https://youtu.be/abc", cold=True), self.dir,
                                    downloader=fake_download)
        self.assertEqual(asked, [("https://youtu.be/abc", 68.0, 102.0)])
        self.assertEqual(base, 68.0)
        self.assertTrue(Path(path).is_file())

    def test_no_video_is_an_error(self):
        with self.assertRaises(FileNotFoundError):
            resolve_source(plan(video=None), self.dir)


class RunTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ep = Path(self._tmp.name) / "ep"
        self.video = Path(self._tmp.name) / "ep.mp4"
        self.video.write_bytes(b"x")

    def tearDown(self):
        self._tmp.cleanup()

    def write_plans(self, *plans):
        folder = self.ep / "stage5" / "scorer"
        folder.mkdir(parents=True, exist_ok=True)
        for p in plans:
            (folder / f"{p.clip_id}.json").write_text(json.dumps(p.model_dump(), ensure_ascii=False),
                                                      encoding="utf-8")
        (folder / "index.json").write_text(json.dumps(
            {"clips": [{"clip_id": p.clip_id, "file": f"{p.clip_id}.json"} for p in plans]}),
            encoding="utf-8")

    def test_renders_every_plan_and_records_failures_without_crashing(self):
        good = plan(video=str(self.video))
        bad = plan(video=None).model_copy(update={"clip_id": "CLIP02"})
        self.write_plans(good, bad)
        ran = []

        def fake_ffmpeg(cmd, cwd):
            ran.append(cmd)
            (Path(cwd) / cmd[-1]).write_bytes(b"mp4")
            return 0, ""

        result = run_render(self.ep, "scorer", runner=fake_ffmpeg)
        self.assertEqual(result["rendered"], 1)
        index = json.loads((self.ep / "stage6/scorer/index.json").read_text(encoding="utf-8"))
        status = {c["clip_id"]: c for c in index["clips"]}
        self.assertEqual(status["CLIP01"]["status"], "ok")
        self.assertEqual(status["CLIP01"]["file"], "CLIP01.mp4")
        self.assertEqual(status["CLIP02"]["status"], "failed")
        self.assertIn("video", status["CLIP02"]["error"])
        self.assertIn("شايف", (self.ep / "stage6/scorer/CLIP01.ass").read_text(encoding="utf-8"))
        self.assertEqual(len(ran), 1)

    def test_an_ffmpeg_error_is_recorded(self):
        self.write_plans(plan(video=str(self.video)))
        result = run_render(self.ep, "scorer", runner=lambda cmd, cwd: (1, "boom: bad input"))
        self.assertEqual(result["rendered"], 0)
        index = json.loads((self.ep / "stage6/scorer/index.json").read_text(encoding="utf-8"))
        self.assertIn("boom", index["clips"][0]["error"])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg not installed")
class RealFFmpegTests(unittest.TestCase):
    """One tiny real render: a 6 s 16:9 test video becomes a 9:16 clip with Arabic captions."""

    def test_real_render_is_9_by_16_and_as_long_as_the_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=25:duration=6",
                            "-f", "lavfi", "-i", "sine=frequency=440:duration=6", "-shortest",
                            "-c:v", "libx264", "-c:a", "aac", str(src)], check=True)
            pieces = [Piece(kind="cold_open", episode_start=4, episode_end=5, video_start=4,
                            video_end=5, out_start=0, out_end=1),
                      Piece(kind="main", episode_start=1, episode_end=3, video_start=1,
                            video_end=3, out_start=1, out_end=3)]
            p = EditPlan(clip_id="CLIP01", episode_id="ep", architecture="scorer", video=str(src),
                         video_offset=0, layout="fit_blur", duration=3, pieces=pieces,
                         captions=[Cue(start=0, end=1, text="ده مثال startup", direction="rtl")],
                         title="تجربة")
            ep = Path(tmp) / "ep"
            folder = ep / "stage5" / "scorer"
            folder.mkdir(parents=True)
            (folder / "CLIP01.json").write_text(json.dumps(p.model_dump(), ensure_ascii=False),
                                                encoding="utf-8")
            (folder / "index.json").write_text(json.dumps({"clips": [{"clip_id": "CLIP01",
                                                                      "file": "CLIP01.json"}]}),
                                               encoding="utf-8")
            result = run_render(ep, "scorer")
            self.assertEqual(result["rendered"], 1, result)
            out = ep / "stage6" / "scorer" / "CLIP01.mp4"
            probe = json.loads(subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "stream=width,height:format=duration",
                 "-of", "json", str(out)], capture_output=True, text=True, check=True).stdout)
            video = [s for s in probe["streams"] if s.get("width")][0]
            self.assertEqual((video["width"], video["height"]), (1080, 1920))
            self.assertAlmostEqual(float(probe["format"]["duration"]), 3.0, delta=0.2)


if __name__ == "__main__":
    unittest.main()
