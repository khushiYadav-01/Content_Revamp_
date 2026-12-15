"""
app/live/audio_upload.py
─────────────────────────
HTTP endpoint for receiving audio chunks from the browser's MediaRecorder API.

The browser records 5-10 second audio blobs and POSTs them here.
The server runs Whisper transcription and returns the transcript text,
which the frontend then sends over the WebSocket as a transcript window.

This decouples audio capture from the WebSocket protocol — the WS only
ever receives text, keeping the live matching hot-path simple.

Endpoint:
    POST /audio/transcribe
    Content-Type: multipart/form-data
    Body: { file: <audio blob>, language: "hi" (optional) }

    Returns: { "transcript": "text...", "language": "hi" }
"""

import asyncio
import os
import tempfile
from fastapi     import APIRouter, UploadFile, File, Form, HTTPException
from app.live.asr_stream import transcribe_chunk

router = APIRouter(prefix="/api/audio", tags=["audio"])


@router.post("/transcribe")
async def transcribe_audio(
    file:     UploadFile = File(..., description="Audio blob from MediaRecorder (.webm/.mp3/.wav)"),
    language: str        = Form("hi", description="BCP-47 language code; 'hi' for Hindi/Hinglish"),
) -> dict:
    """
    Transcribe an audio chunk via Whisper and return the transcript text.

    The frontend sends audio blobs here every ~5-10 seconds; the returned
    transcript is then forwarded by the frontend over the WebSocket connection.
    """
    # Determine file extension from content type or filename
    content_type = file.content_type or ""
    if "webm" in content_type or (file.filename or "").endswith(".webm"):
        suffix = ".webm"
    elif "mp4" in content_type or (file.filename or "").endswith(".mp4"):
        suffix = ".mp4"
    elif "wav" in content_type or (file.filename or "").endswith(".wav"):
        suffix = ".wav"
    else:
        suffix = ".mp3"   # Whisper accepts mp3 as a safe default

    contents = await file.read()
    if not contents:
        raise HTTPException(status_code=400, detail="Empty audio file")

    # Write to a temp file (Whisper API requires a real file object)
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(contents)
        tmp_path = tmp.name

    try:
        # Gemini call is blocking — keep it off the event loop so the WebSocket stays live
        transcript = await asyncio.to_thread(transcribe_chunk, tmp_path, language=language or "hi")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Transcription failed: {exc}")
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass

    return {
        "transcript": transcript,
        "language":   language,
    }
