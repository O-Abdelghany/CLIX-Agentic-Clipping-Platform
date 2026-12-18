# How to run Stage 1 on your PC

Stage 1 turns an episode into 5 files in `episodes/<id>/stage1/`: episode, transcript, speakers,
voice and events. A 2-hour podcast takes about 2 minutes (106-153 s measured on Seif's PC).

## 1. Setup (once)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
For speakers, laughter/music and the local transcription backup, also follow the two steps at the
top of `requirements-stage1.txt` (GPU PyTorch, then the rest). FFmpeg must be installed
(`winget install Gyan.FFmpeg`).

Check the GPU: `python -c "import torch; print(torch.cuda.is_available())"` should print `True`.
Without a GPU everything still works on the CPU, just slower.

## 2. Keys

Copy `.env.example` to `.env` and paste the keys (ask Seif privately; never commit `.env`).

| Key | Needed for | Cost |
|---|---|---|
| `GROQ_API_KEY` | transcription (Groq whisper-large-v3) | free tier |
| `HF_TOKEN` | local speaker labels (pyannote community-1; accept its terms on Hugging Face) | free |
| `PYANNOTEAI_API_KEY` | cloud speaker labels (optional, faster) | free 30-day trial, then **paid** |

With `PYANNOTEAI_API_KEY` empty, Stage 1 uses the free local model by itself.

## 3. Run

```powershell
python -m app.run --file <video or audio> --id <name> --speakers 2
```
- `--speakers N`: give the number of people when you know it. Without it, both speaker tools
  sometimes invent tiny extra speakers.
- `--start 600 --length 60`: a quick 1-minute test.
- `--no-speakers`, `--no-events`, `--local-whisper`: switch parts off or use local transcription.
- Egyptian/mixed podcasts: the defaults (`--language auto --prompt mixed`). English only:
  `--language en --prompt none`.

`python scripts/timed_stage1.py <id> --speakers 2` re-runs Stage 1 on an episode that already has
`stage0/` and prints how long each step takes.

## 4. Tests (no internet, no keys)

```powershell
python -m unittest tests.test_stage0_1_tools tests.test_stage1 tests.test_stage1_gpu tests.test_voice_points_fast tests.test_speakers_cloud
```

## What changed (2026-12-18, Seif)

- Transcription, speakers, pitch and laughter/music now run **at the same time**, and the audio is
  decoded once and shared. `voice_points` uses a binary search (31 s -> 1 s).
- Optional pyannoteAI cloud speakers, with `--speakers`; falls back to local pyannote.
- If a model runs out of GPU memory, it moves to the CPU by itself (from the GPU change on main).
- Known failing check: "event split at a chunk edge" (existed before).
