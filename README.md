# CLIX-Agentic-Clipping-Platform
CLIX is an AI-powered multi-agent platform that transforms long-form videos into engaging short-form clips using intelligent content analysis, context-aware segment selection, automated editing, and AI-generated captions and hooks.

## Pitch preprocessing

Transcription now also returns `pitch_analysis`: a mean voiced pitch in Hz,
variation (standard deviation divided by mean, as a percentage), voiced frame
fraction, and a timeline sampled every 20 ms. Each valid frame includes
`relative_change_percent = 100 * (pitch_hz / mean_pitch_hz - 1)`.
Silence and uncertain/unvoiced frames have null pitch and do not enter the mean.
Every frame also retains `raw_pitch_hz` (the unfiltered pYIN output), `accepted`,
`detector_voiced`, `rms`, and `rejection_reasons`. Raw pitch remains null when
pYIN itself supplies no estimate; no pitch is invented for unvoiced audio.
`pitch_hz` remains the accepted pitch used for averages, preserving existing
behavior. Reasons include `no_pitch_estimate`, `detector_unvoiced`,
`low_voiced_probability`, `too_quiet`, and `outside_speech_interval`.
Several reasons can apply to one frame, so reason counts overlap.
`quality_status` reports `no_pitch`, `limited_coverage` (below 20% accepted
frames in the coverage interval), or `sufficient_coverage`. This is a coverage heuristic, not proof of
accuracy. Accepted/total frame counts and extraction settings are also returned.

Transcription supplies Whisper word timestamps to exclude pauses and restrict
pitch measurements to approximate spoken-word intervals. `speech_pitch_coverage`
uses those intervals as its denominator; `voiced_fraction` still reports the
fraction of the entire recording. Word alignment is approximate, not a dedicated
speech detector. The independent CLI has no transcript, so its coverage basis
remains the whole recording. Silence alone must not be interpreted as extraction
failure. No speech intervals means no accepted speech pitch.

For experiments, `analyze_pitch` accepts `minimum_voiced_probability` (0–1)
and `frame_seconds` (0.032–0.256). Defaults remain 0.5 and 0.064 seconds.
Comparing nine settings on the Richard St. John sample increased speech-interval
coverage from 14.65% to 40.32% by lowering the probability threshold to 0.1
at the existing 1024-sample window. This does not establish accuracy: the
recording has no reference pitch labels. See `pitch_settings_comparison.json`
and `pitch_settings_comparison.png` for the experimental results.

The extractor uses librosa pYIN, a 65–500 Hz search range, voiced probability
at least 0.5, and an RMS floor of 0.001 on decoded floating point audio.
FFmpeg must be installed and available on PATH. Install the pitch dependency
with `python -m pip install librosa==0.11.0`.

Run independently without loading Whisper or the chat model:

```powershell
python -m app.preprocessing.pitch "test videos input/video.mp4" --max-seconds 30 --output pitch_sample.json
python -m unittest discover -s tests -v
```

The baseline is the mean of accepted frames (restricted to speech intervals when
provided), not a separate baseline per speaker.
Music, overlapping voices, quiet speech, and voices outside the search range
can reduce reliability. Pitch variation is a delivery measurement, not a
validated engagement/emotion score. Full-file analysis currently decodes audio
into memory and can add processing time for long recordings.
