"""
app/main.py
────────────
FastAPI application — entry point for the AI Teaching Assistant backend.

Provides:
  WebSocket  /ws/live-class/{lecture_id}  — live classroom pipeline (Section 7.4)
  REST POST  /feedback                    — teacher feedback logging (Section 9)
  REST GET   /health                      — simple health check
  REST GET   /concept/{concept_id}        — fetch concept details from Postgres
  REST POST  /prep/upload                 — trigger offline prep pipeline via API

Run in development:
    cd backend
    uvicorn app.main:app --reload --port 8000

Run in production:
    uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
"""

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware

from app.db.postgres        import connect_db, close_db, get_concept, get_assets_for_concept
from app.live.matcher       import match_transcript_window, reset_state
from app.live.fallback      import fallback_search
from app.feedback.routes    import router as feedback_router
from app.live.audio_upload  import router as audio_router


# ── Lifespan (startup / shutdown) ─────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    await connect_db()
    yield
    await close_db()


# ── App instance ──────────────────────────────────────────────────────────────
app = FastAPI(
    title="AI Teaching Assistant",
    description="Physics Wallah — Government Wallah live classroom AI",
    version="1.0.0",
    lifespan=lifespan,
)

# ── CORS — allow the React dev server (and any configured production domain) ──
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],   # tighten in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Mount routers ──────────────────────────────────────────────────────────────
app.include_router(feedback_router)
app.include_router(audio_router)


# ── Health check ──────────────────────────────────────────────────────────────
@app.get("/health", tags=["system"])
async def health():
    return {"status": "ok", "service": "ai-teaching-assistant"}


# ── Concept details endpoint ──────────────────────────────────────────────────
@app.get("/concept/{concept_id}", tags=["concepts"])
async def get_concept_details(concept_id: str):
    """
    Fetch full concept details + assets from Postgres by concept UUID.
    Called by the frontend after receiving a 'show' WebSocket event.
    """
    concept = await get_concept(concept_id)
    if not concept:
        return {"error": "concept not found"}
    assets = await get_assets_for_concept(concept_id)
    return {"concept": concept, "assets": assets}


# ── Prep pipeline trigger (optional REST API alternative to CLI) ──────────────
@app.post("/prep/upload", tags=["prep"])
async def upload_and_prep(
    file:    UploadFile = File(...),
    subject: str        = Form(...),
):
    """
    Accept a PPT/PDF upload, save it temporarily, and run the prep pipeline.
    Returns immediately with a job acknowledgment (pipeline runs in background).
    """
    import asyncio
    import tempfile

    contents = await file.read()
    suffix   = os.path.splitext(file.filename)[1]

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(contents)
        tmp_path = tmp.name

    # Import here to avoid circular imports at module load time
    from scripts.run_prep_pipeline import run_prep

    # Fire-and-forget in background task
    asyncio.create_task(run_prep(tmp_path, subject))

    return {
        "status":   "queued",
        "filename": file.filename,
        "subject":  subject,
        "message":  "Prep pipeline started. Concepts will be indexed shortly.",
    }


# ── WebSocket: live classroom ─────────────────────────────────────────────────
@app.websocket("/ws/live-class/{lecture_id}")
async def live_class_socket(
    websocket:  WebSocket,
    lecture_id: str,
    subject:    str,
):
    """
    Live classroom WebSocket endpoint (Section 7.4).

    Protocol (client → server):
        Plain text message = rolling transcript window (5-10 seconds of speech)
        JSON message {"action": "reset"} = new lecture started, reset state

    Protocol (server → client):
        {"action": "show",          "concept_id": str, "metadata": dict}
            → display the matched pre-indexed concept card

        {"action": "show_fallback", "data": dict}
            → display live-fetched fallback content (facts + images)

        {"action": "pong"}
            → heartbeat response

    The frontend should fetch full concept details via GET /concept/{concept_id}
    after receiving a "show" action.
    """
    await websocket.accept()
    reset_state()   # fresh state for each new lecture session

    try:
        while True:
            raw = await websocket.receive_text()

            # ── Heartbeat ────────────────────────────────────────────────────
            if raw.strip() == "ping":
                await websocket.send_json({"action": "pong"})
                continue

            # ── Session reset ─────────────────────────────────────────────────
            try:
                import json as _json
                msg = _json.loads(raw)
                if isinstance(msg, dict) and msg.get("action") == "reset":
                    reset_state()
                    await websocket.send_json({"action": "state_reset"})
                    continue
            except ValueError:
                pass   # not JSON — treat as transcript window text

            transcript_window = raw

            # ── Core matching (no LLM — pure vector search + debounce) ────────
            match = match_transcript_window(transcript_window, subject)

            if match is None:
                # Debounce still accumulating, or already displaying this card
                continue

            if match["source"] == "fallback_needed":
                # No confident PPT match — fire live fallback
                result = fallback_search(match["raw_text"])
                await websocket.send_json({
                    "action": "show_fallback",
                    "data":   result,
                })

            else:
                # Happy path: pre-indexed concept matched
                await websocket.send_json({
                    "action":     "show",
                    "concept_id": match["concept_id"],
                    "metadata":   match["metadata"],
                    "distance":   match.get("distance"),
                })

    except WebSocketDisconnect:
        print(f"[ws] Client disconnected — lecture_id={lecture_id}")
    except Exception as exc:
        print(f"[ws] Error in lecture_id={lecture_id}: {exc}")
        try:
            await websocket.send_json({"action": "error", "message": str(exc)})
        except Exception:
            pass
