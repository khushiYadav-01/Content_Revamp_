"""
app/live/asr_stream.py
───────────────────────
Speech-to-Text using Gemini 2.5 Flash via Vertex AI.

Sends audio as an inline base64-encoded Part — no separate Files API upload
needed, which avoids the google-generativeai Files API that doesn't exist
on the Vertex AI endpoint.

Always imports from the single shared llm_client — never instantiates
google.genai directly anywhere else.
"""

import os
import pathlib
import tempfile
from app.llm_client import gemini_model, GEMINI_ASR_MODEL

_TRANSCRIBE_PROMPT = (
    "You are a speech-to-text transcriber. "
    "Transcribe the spoken audio EXACTLY as heard. "
    "The speaker may mix Hindi and English (Hinglish). "
    "Return ONLY the transcript text — no explanations, no formatting."
)

_MIME_MAP = {
    ".mp3":  "audio/mp3",
    ".mp4":  "audio/mp4",
    ".wav":  "audio/wav",
    ".webm": "audio/webm",
    ".ogg":  "audio/ogg",
    ".m4a":  "audio/mp4",
    ".flac": "audio/flac",
    ".aac":  "audio/aac",
}


def transcribe_chunk(audio_file_path: str, language: str = "hi") -> str:
    """
    Transcribe a saved audio chunk using Gemini 2.5 Flash on Vertex AI.
    Audio is sent as an inline Part (base64) — no Files API upload required.
    """
    from google.genai import types as gtypes

    suffix    = pathlib.Path(audio_file_path).suffix.lower()
    mime_type = _MIME_MAP.get(suffix, "audio/mp3")

    with open(audio_file_path, "rb") as f:
        audio_bytes = f.read()

    lang_hint = f" The language is primarily {language}." if language else ""
    prompt    = _TRANSCRIBE_PROMPT + lang_hint

    # Inline audio Part + text prompt
    contents = [
        gtypes.Part.from_bytes(data=audio_bytes, mime_type=mime_type),
        gtypes.Part.from_text(text=prompt),
    ]

    resp = gemini_model.generate_content(contents)
    return (resp.text or "").strip()


async def transcribe_bytes(audio_bytes: bytes, suffix: str = ".webm") -> str:
    """Transcribe raw audio bytes from browser MediaRecorder."""
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(audio_bytes)
        tmp_path = tmp.name
    try:
        return transcribe_chunk(tmp_path)
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def build_rolling_window(buffer: list[str], window_seconds: int = 8) -> str:
    chunks_needed = max(1, window_seconds // 5)
    return " ".join(buffer[-chunks_needed:]).strip()
