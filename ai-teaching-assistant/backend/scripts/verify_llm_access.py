"""
scripts/verify_llm_access.py
─────────────────────────────
Verify all subsystems before running anything else.

  1. Chat (Gemini 2.5 Flash via Vertex AI)    ✓/✗
  2. Local embeddings (sentence-transformers) ✓/✗
  3. ASR (Gemini 2.5 Flash inline audio)      ✓/✗  (skipped without audio file)

Usage:
    cd backend
    python -m scripts.verify_llm_access
"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.llm_client import gemini_model, GEMINI_MODEL, GEMINI_ASR_MODEL


def test_chat() -> None:
    print("→ Testing chat (Vertex AI Gemini) ... ", end="", flush=True)
    from google.genai import types as gtypes
    cfg  = gtypes.GenerateContentConfig(temperature=0.0, max_output_tokens=10)
    resp = gemini_model.generate_content("Reply with just: OK", config=cfg)
    answer = (resp.text or "").strip()
    print(f"✓  model={GEMINI_MODEL}  response='{answer}'")


def test_embedding() -> None:
    print("→ Testing local embeddings ...        ", end="", flush=True)
    from app.prep.embedder import embed_text
    vec = embed_text("The Battle of Plassey was fought in 1757")
    assert isinstance(vec, list) and len(vec) == 384, \
        f"Expected 384-dim list, got {type(vec)} len={len(vec) if hasattr(vec, '__len__') else '?'}"
    print(f"✓  model=all-MiniLM-L6-v2  dims={len(vec)}  (local, no API key)")


def test_asr(audio_path: str = "sample_audio.mp3") -> None:
    print("→ Testing ASR (Gemini inline audio) ...", end="", flush=True)
    if not os.path.exists(audio_path):
        print(f"⚠  Skipped — '{audio_path}' not found. Place any .mp3 in backend/ to test.")
        return
    from app.live.asr_stream import transcribe_chunk
    transcript = transcribe_chunk(audio_path, language="hi")
    print(f"✓  model={GEMINI_ASR_MODEL}  transcript='{transcript[:60]}'")


if __name__ == "__main__":
    print("\n=== AI Teaching Assistant — Access Verification ===\n")

    try:
        test_chat()
    except Exception as exc:
        print(f"✗  Chat FAILED: {exc}")

    try:
        test_embedding()
    except Exception as exc:
        print(f"✗  Embedding FAILED: {exc}")

    try:
        test_asr()
    except Exception as exc:
        print(f"✗  ASR FAILED: {exc}")

    print("\n=== Done ===\n")
