"""Run CLIX stages from one command.

    python -m app.run --url "https://youtu.be/..." --id my_episode
    python -m app.run --file "test videos input/video.mp4" --id test --start 120 --length 300

Stage 0 downloads or converts the audio; Stage 1 transcribes (Groq Whisper
large-v3), labels speakers and finds laughter/music when those tools are set
up, measures the voice, writes the 5 Stage 1 files and runs the checks.
Open episodes/<id> in the CLIX Test Bench to see the result.

Keys go in .env (never in code):  GROQ_API_KEY=...   HF_TOKEN=... (optional, for speakers)
   PYANNOTEAI_API_KEY=... (optional: cloud speakers, faster, paid after the free trial)
If you know how many people talk, pass --speakers N: it stops tiny extra "speakers" (laughs, overlaps).
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path

from app.stage0.ingest import ingest
from app.stage1 import build, transcribe, validate

LANG_CHOICES = {'auto': None, 'ar': 'ar', 'en': 'en'}


def load_env(path='.env'):
    try:
        from dotenv import load_dotenv
        load_dotenv(path)
    except ImportError:          # tiny fallback reader
        if Path(path).exists():
            for line in Path(path).read_text(encoding='utf-8').splitlines():
                if '=' in line and not line.lstrip().startswith('#'):
                    k, v = line.split('=', 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def fresh_cache(audio_path, raw):
    """Saved tool answers belong to one audio file. If the audio changed, forget them."""
    raw = Path(raw)
    raw.mkdir(parents=True, exist_ok=True)
    mark = raw / 'audio.sha256'
    now = hashlib.sha256(Path(audio_path).read_bytes()).hexdigest()
    if mark.exists() and mark.read_text() != now:
        for old in [*raw.glob('chunk_*.json'), *raw.glob('speakers*.json'), raw / 'sound_events.json']:
            old.unlink(missing_ok=True)
    mark.write_text(now)


def stage1(episode_id, *, out='episodes', language=None, prompt=None, local=False,
           speakers=True, events=True, num_speakers=None):
    ep = Path(out) / episode_id
    source = json.loads((ep / 'stage0' / 'source.json').read_text(encoding='utf-8'))
    audio_path = ep / 'stage0' / 'audio.mp3'
    raw = ep / 'stage1' / 'raw'
    fresh_cache(audio_path, raw)
    audio = build.decode_audio(audio_path)      # decoded once; every tool below shares this copy
    silences = build.silence_events(audio)
    duration = len(audio) / build.SAMPLE_RATE
    notes = []
    if not local and not os.environ.get('GROQ_API_KEY'):
        raise SystemExit('GROQ_API_KEY is missing. Put it in .env, or use --local-whisper.')

    # The four tools do not need each other's results, and each uses a different part of the
    # computer (Groq: the internet, speakers: GPU, pitch: CPU, laughter/music: a little GPU).
    # So they run at the same time; Stage 1 takes about as long as the slowest one.
    def run_transcript():
        if local:
            return transcribe.transcribe_local(audio_path, language=language, prompt=prompt)
        return transcribe.transcribe_groq(audio_path, duration=duration, api_key=os.environ['GROQ_API_KEY'], cache_dir=raw,
                                          silences=silences, language=language, prompt=prompt,
                                          loudness=build.frame_db(audio))

    speaker_tool = {}

    def run_speakers():
        """pyannoteAI cloud when PYANNOTEAI_API_KEY is set (faster; paid after the trial),
        otherwise, or if the cloud fails, the free local pyannote model."""
        n = f'_{num_speakers}' if num_speakers else ''
        cloud_key = os.environ.get('PYANNOTEAI_API_KEY')
        if cloud_key:
            from app.stage1.speakers import diarize_cloud
            try:
                turns = diarize_cloud(audio_path, api_key=cloud_key, num_speakers=num_speakers,
                                      cache=raw / f'speakers_cloud{n}.json')
                speaker_tool['speakers'] = 'pyannoteAI precision-2 (cloud)'
                return turns
            except Exception as err:
                notes.append(f'cloud speakers failed, used the local model instead: {err}')
        token = os.environ.get('HF_TOKEN')
        if not token:
            raise RuntimeError('HF_TOKEN is not set')
        from app.stage1.speakers import diarize
        turns = diarize(audio_path, hf_token=token, audio=audio, num_speakers=num_speakers,
                        cache=raw / f'speakers{n}.json')
        speaker_tool['speakers'] = 'pyannote community-1 (local)'
        return turns

    def run_events():
        from app.stage1.sound_events import detect
        return detect(audio_path, cache=raw / 'sound_events.json')

    def run_pitch():                 # the slow pYIN part; the transcript is applied after it
        from app.preprocessing.pitch import pitch_track
        return pitch_track(audio)

    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {'transcript': pool.submit(run_transcript), 'pitch': pool.submit(run_pitch)}
        if speakers:
            jobs['speakers'] = pool.submit(run_speakers)
        if events:
            jobs['laughter/music'] = pool.submit(run_events)
        result, edges = jobs['transcript'].result()     # no transcript = no Stage 1: errors stop here

        def outcome(name):           # optional tools: each failure is reported, never faked
            try:
                return jobs[name].result() if name in jobs else None
            except Exception as err:
                notes.append(f'{name} skipped: {err}')
                return None
        turns, sound, track = outcome('speakers'), outcome('laughter/music'), outcome('pitch')
    model = 'faster-whisper large-v3 (local)' if local else 'Groq whisper-large-v3'
    settings = f"language={language or 'auto'}, prompt={'mixed' if prompt else 'none'}"

    # voice pitch, kept only on the spoken words
    pitch_frames = None
    if track is not None:
        try:
            from app.preprocessing.pitch import analyze_pitch
            words = [(w['start'], w['end']) for s in result['segments'] for w in s['words']]
            pitch_frames = analyze_pitch(audio, speech_intervals=words, track=track).get('frames')
        except Exception as err:
            notes.append(f'pitch skipped: {err}')

    folder = build.build_episode(episode_id, result, audio, out, source=source.get('title'),
                                 pitch_frames=pitch_frames, whisper_model=model, chunk_edges=edges,
                                 speaker_turns=turns, sound_events=sound,
                                 tools={'transcription': f'{model} ({settings})', **speaker_tool})
    report = validate.validate(folder)
    for n in notes:
        print('Note:', n)
    return folder, report


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--id', required=True, help='Episode name (folder under episodes/)')
    g = p.add_mutually_exclusive_group()
    g.add_argument('--url', help='YouTube link (only videos you have permission to use)')
    g.add_argument('--file', help='Local video or audio file')
    p.add_argument('--start', type=float, help='Test window start, seconds')
    p.add_argument('--length', type=float, help='Test window length, seconds')
    p.add_argument('--language', choices=LANG_CHOICES, default='auto')
    p.add_argument('--prompt', choices=['none', 'mixed'], default='mixed',
                   help='mixed = Egyptian Arabic + English example prompt')
    p.add_argument('--local-whisper', action='store_true', help='Use faster-whisper on this computer instead of Groq')
    p.add_argument('--no-speakers', action='store_true')
    p.add_argument('--no-events', action='store_true')
    p.add_argument('--speakers', type=int, help='Number of speakers, if you know it')
    p.add_argument('--out', default='episodes')
    a = p.parse_args()
    load_env()
    if a.url or a.file:
        old = Path(a.out) / a.id
        if (old / 'stage0' / 'audio.mp3').exists() and (old / 'stage1' / 'raw').exists():
            fresh_cache(old / 'stage0' / 'audio.mp3', old / 'stage1' / 'raw')   # note which audio the saved answers are for
        print('Stage 0:', ingest(a.id, url=a.url, file=a.file, out=a.out, start=a.start, length=a.length))
    folder, report = stage1(a.id, out=a.out, language=LANG_CHOICES[a.language],
                            prompt=transcribe.MIXED_PROMPT if a.prompt == 'mixed' else None,
                            local=a.local_whisper, speakers=not a.no_speakers, events=not a.no_events,
                            num_speakers=a.speakers)
    print('Stage 1:', folder)
    for c in report['checks']:
        print(f"  {c['number']:>2} {c['status']:<8} {c['check']}")
    print('Open this folder in the CLIX Test Bench:', folder.parent)


if __name__ == '__main__':
    main()
