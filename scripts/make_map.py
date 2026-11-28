"""Build docs/project_map.json: a map of the CLIX repo for the Project Map artifact.

Run from the repo root:  python scripts/make_map.py
It reads the code (it never runs it), finds what imports what, which files are
entry points, which outside tools each file uses, and runs a health check.
Plain-English descriptions live in DESCRIPTIONS below; update them when a
file's job changes. A file with no description falls back to its docstring.
"""
import ast
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP = {'.venv', 'venv', '__pycache__', '.git', 'node_modules'}

GROUPS = {
    'entry':   {'name': 'Ways to start CLIX', 'about': 'What a person runs: the terminal chat and the Streamlit web page.'},
    'graph':   {'name': 'LangGraph wiring', 'about': 'The graph that decides which agent handles a message, its shared state and the LLM connection.'},
    'agents':  {'name': 'Agents', 'about': 'The workers inside the graph: router, chat, transcription.'},
    'prompts': {'name': 'Prompts', 'about': 'Text instructions given to the LLM.'},
    'preprocessing': {'name': 'Audio measurements', 'about': 'Signal processing that needs no AI model, such as pitch.'},
    'stage1':  {'name': 'Stage 1: Video Analysis', 'about': 'The new pipeline: writes the 5 Stage 1 files and checks them.'},
    'tests':   {'name': 'Tests', 'about': 'Automatic checks with made-up inputs that have known answers.'},
    'tools':   {'name': 'Project tools', 'about': 'Helper scripts for the team, not part of CLIX itself.'},
}

DESCRIPTIONS = {
    'main.py': 'Terminal chat. You type a message, it goes through the LangGraph graph, and the reply is printed. Keeps the chat history between turns.',
    'streamlit_app.py': 'The current web page. Lets you chat with CLIX or upload a video/audio file; the file is saved to a temp file and its path is sent through the graph for transcription.',
    'app/graph/graph.py': 'Builds the LangGraph graph: START -> orchestrator -> (transcription OR chatting_agent) -> END. This is the "brain wiring" both entry points call.',
    'app/graph/state.py': 'The shared notebook every node reads and writes: the message list, where to route next, and the pitch analysis result.',
    'app/graph/routing.py': 'Tiny helper: reads "route_to" from the state so the graph knows which node runs next.',
    'app/graph/llm.py': 'Connects to the Groq API (model openai/gpt-oss-120b) using GROQ_API_KEY from .env. Every LLM call in the app goes through this one object.',
    'app/agents/orchestrator.py': 'The router. If the last message ends in a media file extension (.mp4, .mp3, ...) it sends it to transcription; otherwise it calls the LLM and sends it to chat.',
    'app/agents/chatting_agent.py': 'Answers normal chat messages with the LLM, using the CLIX system prompt.',
    'app/agents/transcription_agent.py': 'Transcribes a file with local Whisper "tiny" (word timestamps on), then runs the pitch analysis on the spoken-word intervals and returns a text summary.',
    'app/system_prompt/chat_prompt.py': 'The instructions that tell the LLM who CLIX is and what it can do (transcription now; clipping "coming soon").',
    'app/preprocessing/pitch.py': 'Measures voice pitch over time with librosa pYIN (no AI model). Rejects silence and unsure frames and explains why. A delivery measurement, not an emotion score. Also runs alone from the terminal.',
    'app/stage1/build.py': 'Stage 1 writer. Turns a Whisper result + the media file into the 5 Stage 1 files (episode, transcript, speakers, voice, events) under episodes/<id>/stage1/. Things not measured yet are written as empty/null.',
    'app/stage1/validate.py': 'Stage 1 checker. Runs the 11 code checks from the Stage 1 doc and writes checks.json; lists the 6 ear checks for a person.',
    'app/stage1/__init__.py': 'Marks app/stage1 as a Python package so it can be imported.',
    'tests/test_pitch.py': 'Tests pitch.py with pure tones (150 Hz should measure 150 Hz), silence, and broken input.',
    'tests/test_stage1.py': 'Tests the Stage 1 writer and checker: sentence splitting, language tags, silence detection, and that broken data is caught.',
    'scripts/make_map.py': 'This script: reads the repo and writes docs/project_map.json for the Project Map artifact.',
}

EXTERNAL = {
    'langgraph': ('LangGraph', 'library', 'Runs the graph of agents'),
    'langchain_groq': ('Groq API', 'online service', 'Hosted LLM (free tier); needs GROQ_API_KEY'),
    'dotenv': ('python-dotenv', 'library', 'Loads keys from .env'),
    'whisper': ('Whisper (local)', 'AI model', 'Speech to text on your own computer'),
    'librosa': ('librosa', 'library', 'Audio analysis (pitch)'),
    'numpy': ('NumPy', 'library', 'Number arrays and math'),
    'streamlit': ('Streamlit', 'library', 'Quick Python web pages'),
    'ffmpeg': ('FFmpeg', 'program', 'Decodes audio/video; must be installed on PATH'),
}
PACKAGE_NAME = {'dotenv': 'python-dotenv', 'langchain_groq': 'langchain-groq', 'whisper': 'openai-whisper',
                'yt_dlp': 'yt-dlp', 'langgraph': 'langgraph', 'librosa': 'librosa', 'numpy': 'numpy',
                'streamlit': 'streamlit', 'typing_extensions': 'typing-extensions'}

FLOWS = [
    {'name': 'Chat in the terminal', 'steps': [
        ['main.py', 'You type a message; it is added to the history.'],
        ['app/graph/graph.py', 'graph.invoke() starts the graph with the history.'],
        ['app/agents/orchestrator.py', 'Not a file path, so it asks the LLM and routes to "chat".'],
        ['app/graph/llm.py', 'The request goes to the Groq API.'],
        ['app/agents/chatting_agent.py', 'Asks the LLM again with the CLIX system prompt and returns the reply.'],
        ['main.py', 'Prints the reply.']]},
    {'name': 'Upload a video in Streamlit', 'steps': [
        ['streamlit_app.py', 'Saves the upload to a temp file and sends its path as a message.'],
        ['app/agents/orchestrator.py', 'The path ends in .mp4, so it routes to "transcription".'],
        ['app/agents/transcription_agent.py', 'Whisper tiny transcribes with word timestamps.'],
        ['app/preprocessing/pitch.py', 'FFmpeg decodes the audio; pYIN measures pitch on the spoken words.'],
        ['app/agents/transcription_agent.py', 'Returns language, transcript and a pitch summary.'],
        ['streamlit_app.py', 'Shows it as a chat message, then deletes the temp file.']]},
    {'name': 'Stage 1 (new pipeline, run by hand)', 'steps': [
        ['app/stage1/build.py', 'Reads a saved Whisper result and the media file (FFmpeg decode).'],
        ['app/stage1/build.py', 'Groups words into sentences, finds silences, measures voice each second.'],
        ['app/stage1/build.py', 'Writes episodes/<id>/stage1/*.json.'],
        ['app/stage1/validate.py', 'Runs checks 1-11 and writes checks.json.'],
        ['CLIX Test Bench', 'You open the episode folder in the Test Bench artifact to see the result.']]},
]

STAGES = [
    (0, 'Ingest', 'not built', []),
    (1, 'Video Analysis', 'built', ['app/stage1/build.py', 'app/stage1/validate.py', 'app/agents/transcription_agent.py', 'app/preprocessing/pitch.py']),
    (2, 'Video Understanding', 'designed', []),
    (3, 'Clip Discovery', 'designed', []),
    (4, 'Evaluation & Ranking', 'designed', []),
    (5, 'Editing Planning', 'not built', []),
    (6, 'Rendering', 'not built', []),
    (7, 'Human Review', 'not built', []),
]


def group_of(path):
    if path in ('main.py', 'streamlit_app.py'):
        return 'entry'
    parts = path.split('/')
    if parts[0] == 'tests':
        return 'tests'
    if parts[0] == 'scripts':
        return 'tools'
    if parts[0] == 'app' and len(parts) > 2:
        return {'system_prompt': 'prompts'}.get(parts[1], parts[1])
    return 'entry'


def git(*args):
    try:
        return subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True, timeout=30).stdout
    except Exception:
        return ''


def scan():
    files = {}
    for path in sorted(ROOT.rglob('*.py')):
        if any(p in SKIP for p in path.parts):
            continue
        rel = path.relative_to(ROOT).as_posix()
        src = path.read_text(encoding='utf-8', errors='replace')
        tree = ast.parse(src)
        imports, functions = set(), []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                doc = (ast.get_docstring(node) or '').strip().split('\n')[0]
                functions.append({'name': node.name, 'kind': 'class' if isinstance(node, ast.ClassDef) else 'function',
                                  'line': node.lineno, 'doc': doc})
        doc = (ast.get_docstring(tree) or '').strip().split('\n')[0]
        files[rel] = {
            'id': rel, 'group': group_of(rel), 'lines': src.count('\n') + 1,
            'about': DESCRIPTIONS.get(rel) or doc or 'No description yet.',
            'functions': functions, 'imports': sorted(imports),
            'entry_point': "__name__ == '__main__'" in src or '__name__ == "__main__"' in src or rel == 'streamlit_app.py',
            'uses_ffmpeg': rel != 'scripts/make_map.py' and ("'ffmpeg'" in src or '"ffmpeg"' in src),
            'reads_env': 'getenv' in src,
            'src': src,
        }
    modules = {f[:-3].replace('/', '.'): f for f in files}
    for f in files.values():
        f['uses'] = sorted({modules[m] for m in f['imports'] if m in modules and modules[m] != f['id']})
        ext = {m.split('.')[0] for m in f['imports']} & set(EXTERNAL)
        if f.pop('uses_ffmpeg'):
            ext.add('ffmpeg')
        f['external'] = sorted(ext)
        f['third_party'] = sorted({m.split('.')[0] for m in f['imports']} & set(PACKAGE_NAME))
    for f in files.values():
        f['used_by'] = sorted(g['id'] for g in files.values() if f['id'] in g['uses'])
    return files


def reachable(files, starts):
    seen, todo = set(), [s for s in starts if s in files]
    while todo:
        f = todo.pop()
        if f in seen:
            continue
        seen.add(f)
        todo.extend(files[f]['uses'])
    return seen


def health(files):
    checks = []

    def add(status, title, detail, fix=''):
        checks.append({'status': status, 'title': title, 'detail': detail, 'fix': fix})

    # Keys written in code: report where, never the value.
    hits = []
    for f in files.values():
        if f['id'] == 'scripts/make_map.py':
            continue
        for i, line in enumerate(f['src'].split('\n'), 1):
            if re.search(r'(gsk_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|api_key\s*=\s*["\'][^"\']{12,})', line):
                hits.append(f"{f['id']} line {i}")
    add('fail' if hits else 'pass', 'Keys written in code',
        ', '.join(hits) if hits else 'No API keys found in .py files. Keys are read from .env.',
        'Move the key to .env and read it with os.getenv.' if hits else '')

    ignore = (ROOT / '.gitignore').read_text(encoding='utf-8') if (ROOT / '.gitignore').exists() else ''
    ignored = '.env' in ignore.split()
    add('pass' if ignored else 'fail', '.env is ignored by Git',
        '.gitignore lists .env, so new commits will not include your keys.' if ignored else '.env is not in .gitignore.',
        '' if ignored else 'Add .env to .gitignore.')

    history = [l for l in git('log', '--all', '--oneline', '--', '.env').splitlines() if l.strip()]
    if history:
        add('warn', '.env was committed in the past',
            f'{len(history)} commit(s) touched .env, so an old key is still readable in Git history (and on GitHub).',
            'Delete that key in the Groq console and create a new one.')

    tracked = git('ls-files').splitlines()
    pyc = [t for t in tracked if t.endswith('.pyc')]
    if pyc:
        add('warn', 'Python cache files are in Git', f'{len(pyc)} .pyc files are tracked (they were added before .gitignore).',
            'Run git rm -r --cached on the __pycache__ folders, then commit.')
    media = [t for t in tracked if t.lower().endswith(('.mp4', '.mkv', '.mp3', '.wav'))]
    if media:
        add('warn', 'Video/audio files are in Git', ', '.join(media) + ' (large files make cloning slow).',
            'Keep test media out of Git; share it another way.')

    req_text = (ROOT / 'requirements.txt').read_text(encoding='utf-8') if (ROOT / 'requirements.txt').exists() else ''
    req_lines = [l.split('#')[0].strip() for l in req_text.splitlines() if l.split('#')[0].strip()]
    req_names = {re.split(r'[=<>~!\[]', l)[0].strip().lower() for l in req_lines}
    broken = [l for l in req_lines if l.endswith('-')]
    if broken:
        add('fail', 'requirements.txt has an unfinished line', ', '.join(broken) + ' is not a real package name.',
            'Change it to langchain-groq.')
    used = {p for f in files.values() for p in f['third_party']}
    missing = sorted(PACKAGE_NAME[p] for p in used if PACKAGE_NAME[p].lower() not in req_names and p != 'typing_extensions')
    add('warn' if missing else 'pass', 'Every imported package is in requirements.txt',
        ('Missing: ' + ', '.join(missing)) if missing else 'All third-party imports are listed.',
        'Add them so a teammate can install everything with one command.' if missing else '')

    app_files = reachable(files, ['main.py', 'streamlit_app.py'])
    loose = sorted(f for f in files if files[f]['group'] == 'stage1' and f not in app_files and not f.endswith('__init__.py'))
    if loose:
        add('info', 'New pipeline is not connected to the app yet',
            'These run on their own from the terminal; main.py and streamlit_app.py never call them: ' + ', '.join(loose) + '.',
            'Expected for now. They join the app when the LangGraph pipeline replaces the chatbot routing.')

    tested = {u for f in files.values() if f['group'] == 'tests' for u in f['uses']}
    code = [f for f in files if files[f]['group'] not in ('tests', 'tools', 'prompts', 'entry') and not f.endswith('__init__.py')]
    untested = sorted(f for f in code if f not in tested)
    add('info', 'Files with tests', f"{len(code) - len(untested)} of {len(code)} code files have tests. No tests yet: {', '.join(untested)}.",
        'Agents call the LLM or Whisper; test them with mocked calls.')

    loose_results = [p.name for p in ROOT.glob('pitch_*') if p.is_file()]
    if loose_results:
        add('info', 'Experiment results sit in the repo root', f'{len(loose_results)} pitch_* files.',
            'Move them into results/ and add results/ to .gitignore.')
    return checks, app_files


def main():
    files = scan()
    checks, app_files = health(files)
    for f in files.values():
        f['in_app'] = f['id'] in app_files
        f.pop('src')
    group_edges = {}
    for f in files.values():
        for u in f['uses']:
            a, b = f['group'], files[u]['group']
            if a != b:
                group_edges[(a, b)] = group_edges.get((a, b), 0) + 1
    status = git('status', '--porcelain').splitlines()
    data = {
        'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'commit': git('log', '-1', '--format=%h %s').strip(),
        'uncommitted_changes': len(status),
        'groups': [{'id': g, **GROUPS[g], 'files': sorted(f for f in files if files[f]['group'] == g)}
                   for g in GROUPS if any(files[f]['group'] == g for f in files)],
        'files': list(files.values()),
        'group_edges': [{'from': a, 'to': b, 'count': n} for (a, b), n in sorted(group_edges.items())],
        'external': [{'id': k, 'name': v[0], 'kind': v[1], 'about': v[2],
                      'used_by': sorted(f['id'] for f in files.values() if k in f['external'])}
                     for k, v in EXTERNAL.items() if any(k in f['external'] for f in files.values())],
        'flows': FLOWS,
        'stages': [{'n': n, 'name': name, 'status': st, 'files': fl} for n, name, st, fl in STAGES],
        'health': checks,
    }
    out = ROOT / 'docs' / 'project_map.json'
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'Wrote {out.relative_to(ROOT)}: {len(files)} files, {len(data["group_edges"])} group links, {len(checks)} health checks')


if __name__ == '__main__':
    main()
