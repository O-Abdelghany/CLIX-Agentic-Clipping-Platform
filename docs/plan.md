# CLIX build plan (from planning chat, 27 Nov 2026)

## Why change
Today CLIX is a chatbot: message -> orchestrator -> (transcribe OR chat).
The proposal describes a pipeline: link in -> fixed stages -> clips out.
LangGraph stays; each node becomes a stage instead of a chat agent.
Chat can remain as a small extra ("make this clip shorter").

## File changes
| File / part | Change |
|---|---|
| streamlit_app.py, main.py | Replace with FastAPI backend: POST /jobs, GET /jobs/{id} |
| app/agents/orchestrator.py | Remove file-extension routing; fixed stage order + S4<->S5 loop |
| app/agents/transcription_agent.py | Becomes S2: Groq Whisper (word timestamps) + analyze_file() |
| app/preprocessing/pitch.py | Keep unchanged; use as the "energy" booster only |
| new app/stages/ingest.py | yt-dlp audio-only download; file-upload fallback |
| new app/stages/understanding.py | LLM: topics, Q&A pairs, stories, jokes |
| new app/stages/clip_builder.py | LLM: clips in Clip Spec JSON |
| new app/stages/evaluator.py | Separate prompt/model judges clips without S4 scores |
| new app/stages/render.py | FFmpeg cut, 9:16 crop, burned captions |
| state | Shared Timeline JSON saved per job |
| requirements.txt | langchain- -> langchain-groq; add python-dotenv, numpy, fastapi, uvicorn, yt-dlp |
| repo root | Move pitch_*.json into results/ and gitignore it |

## Transcription
Switch from local Whisper tiny to Groq whisper-large-v3 (free tier; better for
Egyptian Arabic). Keep local faster-whisper as fallback. Compress audio to mono,
low bitrate (1 h at 32 kbps ~ 14 MB) to stay under the 25 MB free-tier limit.

## Demo (~5 min)
1. Paste a podcast link (Egyptian Arabic-English, with permission).
2. Live progress per stage.
3. Analysis screen: transcript, topic timeline, energy (pitch) chart.
4. ~5 clips: title, per-criterion scores, one-line reason.
5. Show a clip the evaluator rejected, why, and the improved version.
6. Play final vertical clip with captions; approve; download.
Backup: one fully processed job saved on disk.
Preview trick: preview clips in the YouTube embed player with start/end times.

## Examiner questions to prepare
- Why agents and not one big prompt? (the S5 rejection loop shows it)
- How do you evaluate clip quality?
- Is downloading YouTube legal? (permission-only demo; creator's channel/upload in production)
- How do you handle Arabic-English code-switching?
- Why pitch, and what does it NOT measure?
- What does it cost? (free tiers; local run)
