"""Run CLIX stages from one command.

    python -m app.run --url "https://youtu.be/..." --id my_episode
    python -m app.run --file "test videos input/video.mp4" --id test --start 120 --length 300

Stage 0 downloads or converts the audio; Stage 1 transcribes (Groq Whisper
large-v3), labels speakers and finds laughter/music when those tools are set
up, measures the voice, writes the 5 Stage 1 files and runs the checks.
Open episodes/<id> in the CLIX Test Bench to see the result.

Keys go in .env (never in code):  GROQ_API_KEY=...   HF_TOKEN=... (optional, for speakers)
"""
import argparse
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


def stage1(episode_id, *, out='episodes', language=None, prompt=None, local=False,
           speakers=True, events=True, num_speakers=None):
    ep = Path(out) / episode_id
    source = json.loads((ep / 'stage0' / 'source.json').read_text(encoding='utf-8'))
    audio_path = ep / 'stage0' / 'audio.mp3'
    raw = ep / 'stage1' / 'raw'
    audio = build.decode_audio(audio_path)
    silences = build.silence_events(audio)
    duration = len(audio) / build.SAMPLE_RATE

    # 1. transcript
    if local:
        result, edges = transcribe.transcribe_local(audio_path, language=language, prompt=prompt)
        model = 'faster-whisper large-v3 (local)'
    else:
        key = os.environ.get('GROQ_API_KEY')
        if not key:
            raise SystemExit('GROQ_API_KEY is missing. Put it in .env, or use --local-whisper.')
        result, edges = transcribe.transcribe_groq(audio_path, duration=duration, api_key=key, cache_dir=raw,
                                                   silences=silences, language=language, prompt=prompt)
        model = 'Groq whisper-large-v3'
    settings = f"language={language or 'auto'}, prompt={'mixed' if prompt else 'none'}"

    # 2. speakers and sound events: optional, each failure is reported, never faked
    turns = sound = None
    notes = []
    if speakers:
        token = os.environ.get('HF_TOKEN')
        if not token:
            notes.append('speakers skipped: HF_TOKEN is not set')
        else:
            try:
                from app.stage1.speakers import diarize
                turns = diarize(audio_path, hf_token=token, cache=raw / 'speakers.json', num_speakers=num_speakers)
            except Exception as err:
                notes.append(f'speakers skipped: {err}')
    if events:
        try:
            from app.stage1.sound_events import detect
            sound = detect(audio_path, cache=raw / 'sound_events.json')
        except Exception as err:
            notes.append(f'laughter/music skipped: {err}')

    # 3. voice pitch on the spoken words
    pitch_frames = None
    try:
        from app.preprocessing.pitch import analyze_file
        words = [(w['start'], w['end']) for s in result['segments'] for w in s['words']]
        pitch_frames = analyze_file(str(audio_path), speech_intervals=words).get('frames')
    except Exception as err:
        notes.append(f'pitch skipped: {err}')

    folder = build.build_episode(episode_id, result, audio, out, source=source.get('title'),
                                 pitch_frames=pitch_frames, whisper_model=model, chunk_edges=edges,
                                 speaker_turns=turns, sound_events=sound,
                                 tools={'transcription': f'{model} ({settings})'})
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
