import whisper
from app.graph.state import State
from app.preprocessing.pitch import analyze_file

model = whisper.load_model("tiny") #future use we may use turbo as it has better accuracy


def transcription_agent(state: State) -> dict:
    last_message = state["messages"][-1]
    audio_path = last_message.content if hasattr(last_message, "content") else last_message["content"]

    result = model.transcribe(audio_path, word_timestamps=True)

    detected_language = result.get("language", "unknown")
    text = result["text"]

    # Word intervals omit pauses between words, unlike a whole segment interval.
    # Whisper alignment is approximate and is not a separate speech detector.
    speech_intervals = [
        (word['start'], word['end'])
        for segment in result.get('segments', [])
        for word in segment.get('words', [])
    ]
    pitch = analyze_file(audio_path, speech_intervals=speech_intervals)
    if pitch['mean_pitch_hz'] is None:
        pitch_summary = 'No reliable voiced pitch detected.'
    else:
        pitch_summary = (
            f"Average voiced pitch: {pitch['mean_pitch_hz']:.1f} Hz. "
            f"Pitch variation relative to average: {pitch['variation_percent']:.1f}%. "
            'Baseline uses accepted pitch within approximate spoken-word intervals; speakers are not separated. '
            f"Pitch coverage during those intervals: {100 * pitch['speech_pitch_coverage']:.1f}%."
        )
        if pitch['quality_status'] == 'limited_coverage':
            pitch_summary += ' Limited coverage: accepted pitch covers less than 20% of the spoken-word intervals.'

    return {
    "messages": [{"role": "assistant", "content": f"Detected language: {detected_language}\n\nTranscription:\n{text}\n\nPitch analysis:\n{pitch_summary}"}],
    "pitch_analysis": pitch,
    "route_to": "end"
}

