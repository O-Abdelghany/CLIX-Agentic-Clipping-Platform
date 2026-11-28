"""Stage 0 (Ingest): a YouTube link or a local file in, episode audio out.

    episodes/<episode_id>/stage0/
        audio.mp3     16 kHz mono MP3 at 32 kbps (about 14 MB per hour of audio)
        source.json   where it came from, title, duration, original file

Only process videos you have permission to use. YouTube blocks downloads from
cloud servers, so run this from a home connection.
"""
import argparse
import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

AUDIO_ARGS = ['-vn', '-ac', '1', '-ar', '16000', '-c:a', 'libmp3lame', '-b:a', '32k']


def run_ffmpeg(args):
    result = subprocess.run(['ffmpeg', '-y', '-v', 'error', *args], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError('FFmpeg failed: ' + result.stderr.strip())


def media_duration(path):
    """Length in seconds, read with ffprobe."""
    result = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                             '-of', 'default=nw=1:nk=1', str(path)], capture_output=True, text=True)
    try:
        return round(float(result.stdout.strip()), 3)
    except ValueError:
        raise RuntimeError(f'Could not read the length of {path}: {result.stderr.strip()}')


def to_episode_audio(src, dst, *, start=None, length=None):
    """Convert any audio or video to the episode format; optionally keep only a window."""
    window = []
    if start is not None:
        window += ['-ss', str(start)]
    if length is not None:
        window += ['-t', str(length)]
    run_ffmpeg([*window, '-i', str(src), *AUDIO_ARGS, str(dst)])


def download_audio(url, workdir):
    """Download the best audio stream with yt-dlp. Returns (path, info)."""
    import yt_dlp
    options = {'format': 'bestaudio/best', 'outtmpl': str(Path(workdir) / 'download.%(ext)s'),
               'quiet': True, 'noprogress': True, 'noplaylist': True}
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=True)
            return Path(ydl.prepare_filename(info)), info
    except Exception as err:   # yt-dlp raises its own error types
        message = str(err)
        if 'Sign in to confirm' in message:
            message += ('\nYouTube is blocking this connection as a bot. This happens on cloud servers; '
                        'run CLIX from a home internet connection instead.')
        raise RuntimeError('Download failed: ' + message) from err


def ingest(episode_id, *, url=None, file=None, out='episodes', start=None, length=None,
           downloader=download_audio):
    """Write stage0/audio.mp3 and stage0/source.json. `start`/`length` keep a test window (seconds)."""
    if bool(url) == bool(file):
        raise ValueError('Give exactly one of url or file.')
    stage0 = Path(out) / episode_id / 'stage0'
    stage0.mkdir(parents=True, exist_ok=True)
    audio = stage0 / 'audio.mp3'
    source = {'episode_id': episode_id, 'created_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
              'window': {'start': start, 'length': length} if (start is not None or length is not None) else None,
              'rights_note': 'Only process videos you have permission to use.'}
    if url:
        with tempfile.TemporaryDirectory() as tmp:
            path, info = downloader(url, tmp)
            to_episode_audio(path, audio, start=start, length=length)
        source.update({'kind': 'youtube', 'url': url, 'title': info.get('title'), 'channel': info.get('uploader'),
                       'original_duration': info.get('duration'), 'video_for_render': url})
    else:
        file = Path(file).resolve()
        if not file.exists():
            raise FileNotFoundError(f'No such file: {file}')
        to_episode_audio(file, audio, start=start, length=length)
        source.update({'kind': 'file', 'file': str(file), 'title': file.stem,
                       'original_duration': media_duration(file), 'video_for_render': str(file)})
    source['duration'] = media_duration(audio)
    source['audio'] = 'audio.mp3'
    source['audio_bytes'] = audio.stat().st_size
    (stage0 / 'source.json').write_text(json.dumps(source, ensure_ascii=False, indent=1), encoding='utf-8')
    return stage0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--id', required=True, help='Episode name, used as the folder name')
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument('--url'); g.add_argument('--file')
    p.add_argument('--start', type=float, help='Keep audio from this second (for quick tests)')
    p.add_argument('--length', type=float, help='Keep this many seconds')
    p.add_argument('--out', default='episodes')
    a = p.parse_args()
    print('Stage 0 written to', ingest(a.id, url=a.url, file=a.file, out=a.out, start=a.start, length=a.length))


if __name__ == '__main__':
    main()
