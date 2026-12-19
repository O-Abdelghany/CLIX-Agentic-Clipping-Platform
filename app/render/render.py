"""Stage 6: turn one Stage 5 edit plan into a 9:16 video. No choices are made here.

  1. Source video: the local file in the plan, or (for a YouTube URL) only the clip's span,
     downloaded with yt-dlp, original audio track, plus a small margin.
  2. Caption file (.ass, the subtitle format FFmpeg's libass draws): one line per caption,
     the title at the top. Arabic stays exactly as Stage 1 wrote it; libass (with fribidi and
     harfbuzz) joins the letters and lays them out right to left. Each caption starts with an
     invisible direction mark so mixed Arabic-English lines keep their sentence's direction.
  3. One FFmpeg call: cut each piece (cold open, main part), join them, frame to 9:16
     (fit_blur or center_crop), burn in the captions.
"""

import subprocess
from pathlib import Path

from app.config import (RENDER_CAPTION_MARGIN, RENDER_CAPTION_SIZE, RENDER_CRF,
                        RENDER_DOWNLOAD_MARGIN_SECONDS, RENDER_FONT, RENDER_FPS, RENDER_HEIGHT,
                        RENDER_TITLE_SIZE, RENDER_VIDEO_FORMAT, RENDER_WIDTH)
from app.schemas.edit import EditPlan

RLM, LRM = "\u200f", "\u200e"  # invisible right-to-left / left-to-right marks
LAYOUTS = ("fit_blur", "center_crop")


# ---------------- 1. source video ----------------

def is_url(video: str) -> bool:
    return video.startswith(("http://", "https://"))


def download_section(url: str, start: float, end: float, dest: str | Path) -> str:
    """Download only [start, end] seconds of a video with yt-dlp (cuts at exact times)."""
    import yt_dlp
    from yt_dlp.utils import download_range_func
    dest = Path(dest)
    options = {"format": RENDER_VIDEO_FORMAT, "outtmpl": str(dest.with_suffix("")) + ".%(ext)s",
               "download_ranges": download_range_func(None, [(start, end)]),
               "force_keyframes_at_cuts": True, "merge_output_format": "mp4",
               "quiet": True, "noprogress": True, "noplaylist": True}
    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)
    path = Path(ydl.prepare_filename(info)).with_suffix(".mp4")
    return str(path if path.is_file() else dest)


def resolve_source(plan: EditPlan, workdir: str | Path, downloader=download_section,
                   margin: float = RENDER_DOWNLOAD_MARGIN_SECONDS) -> tuple[str, float]:
    """(video file to cut, video time where that file starts). Raises FileNotFoundError."""
    if not plan.video:
        raise FileNotFoundError("no source video in the edit plan (stage0/source.json missing?)")
    if not is_url(plan.video):
        if not Path(plan.video).is_file():
            raise FileNotFoundError(f"source video not found: {plan.video}")
        return plan.video, 0.0
    start = max(0.0, min(p.video_start for p in plan.pieces) - margin)
    end = max(p.video_end for p in plan.pieces) + margin
    dest = Path(workdir) / f"{plan.clip_id}_source.mp4"
    dest.parent.mkdir(parents=True, exist_ok=True)
    return downloader(plan.video, start, end, dest), start


# ---------------- 2. caption file ----------------

def ass_time(seconds: float) -> str:
    cs = int(round(max(0.0, seconds) * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _ass_text(text: str) -> str:
    return " ".join(text.split()).replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def make_ass(plan: EditPlan) -> str:
    # Style fields: Name, Font, Size, Primary, Secondary, Outline, Back, Bold, Italic, Underline,
    # StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment,
    # MarginL, MarginR, MarginV, Encoding. Alignment 2 = bottom centre, 8 = top centre.
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {RENDER_WIDTH}
PlayResY: {RENDER_HEIGHT}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{RENDER_FONT},{RENDER_CAPTION_SIZE},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,5,0,2,80,80,{RENDER_CAPTION_MARGIN},1
Style: Title,{RENDER_FONT},{RENDER_TITLE_SIZE},&H00FFFFFF,&H00FFFFFF,&H00000000,&HB0000000,1,0,0,0,100,100,0,0,3,18,0,8,80,80,220,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    if plan.title:
        lines.append(f"Dialogue: 0,{ass_time(0)},{ass_time(plan.duration)},Title,,0,0,0,,"
                     f"{RLM}{_ass_text(plan.title)}")
    for c in plan.captions:
        mark = RLM if c.direction == "rtl" else LRM
        lines.append(f"Dialogue: 1,{ass_time(c.start)},{ass_time(c.end)},Caption,,0,0,0,,"
                     f"{mark}{_ass_text(c.text)}")
    return head + "\n".join(lines) + "\n"


# ---------------- 3. FFmpeg ----------------

def ffmpeg_command(plan: EditPlan, src: str, base: float, ass_name: str, out_name: str) -> list[str]:
    """One FFmpeg call. `base` is the video time where `src` starts (0 for the whole video).
    `ass_name` and `out_name` are relative to the folder FFmpeg runs in (this avoids escaping
    Windows paths inside the filter text)."""
    if plan.layout not in LAYOUTS:
        raise ValueError(f"unknown layout {plan.layout!r}; use one of {LAYOUTS}")
    w, h = RENDER_WIDTH, RENDER_HEIGHT
    cmd = ["ffmpeg", "-y", "-v", "error"]
    parts, joins = [], ""
    for i, p in enumerate(plan.pieces):
        cmd += ["-ss", f"{p.video_start - base:.3f}", "-t", f"{p.video_end - p.video_start:.3f}",
                "-i", src]
        parts.append(f"[{i}:v]fps={RENDER_FPS},setsar=1,format=yuv420p[v{i}];"
                     f"[{i}:a]aresample=48000[a{i}]")
        joins += f"[v{i}][a{i}]"
    graph = ";".join(parts) + f";{joins}concat=n={len(plan.pieces)}:v=1:a=1[cv][a];"
    fill = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
    if plan.layout == "fit_blur":
        graph += (f"[cv]split[bg0][fg0];[bg0]{fill},boxblur=20:2[bg];"
                  f"[fg0]scale={w}:{h}:force_original_aspect_ratio=decrease[fg];"
                  f"[bg][fg]overlay=(W-w)/2:(H-h)/2,ass={ass_name}[v]")
    else:
        graph += f"[cv]{fill},ass={ass_name}[v]"
    return cmd + ["-filter_complex", graph, "-map", "[v]", "-map", "[a]",
                  "-c:v", "libx264", "-preset", "veryfast", "-crf", str(RENDER_CRF),
                  "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_name]


def run_ffmpeg(cmd: list[str], cwd: str | Path) -> tuple[int, str]:
    """(exit code, last part of FFmpeg's error output). Never raises."""
    try:
        done = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return 127, "ffmpeg not found; install FFmpeg and put it on PATH"
    return done.returncode, done.stderr[-2000:]
