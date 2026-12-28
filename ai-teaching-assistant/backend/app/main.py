"""
app/main.py
────────────
Visual Scrapbook v2 — FastAPI application entry point.

REST endpoints:
  GET  /health                          — health check
  GET  /api/subjects                    — list all subjects
  GET  /api/subjects/{subject}/chapters — list chapters with ready status
  GET  /api/chapter/{chapter_id}/topics — all topics + approved assets for a chapter
  GET  /api/topic/{topic_id}/assets     — approved assets for one topic
  POST /api/feedback                    — save teacher feedback / asset action
  POST /prep/upload                     — trigger offline prep pipeline (admin)

WebSocket:
  WS /ws/live/{session_id}
     query params: subject, chapter_name
     Protocol documented below.

Run:
    uvicorn app.main:app --reload --port 8000
"""

import os
import json
import uuid
import time
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

load_dotenv()

from app.db.postgres import (
    connect_db, close_db,
    get_chapter_by_name, get_chapter_topics,
    get_approved_assets, get_topic_by_id,
    create_live_session, end_live_session,
    save_transcript_log, save_feedback,
    get_pool,
)
from app.live.asr_stream import transcribe_chunk
from app.live.matcher_v2 import (
    ChapterState, load_chapter,
    force_topic, reset_state, MatchResult, force_beat,
)
from app.live.audio_upload import router as audio_router
from app.live.asr_streaming import create_transcriber, collect_hints
from app.live.follow import Follower, Event, revealed_for, reveal_all

# ── Safe JSON serialization (UUID → str) ────────────────────────────────────
def _safe(obj):
    """Recursively convert UUIDs and other non-serializable types to str."""
    if isinstance(obj, dict):
        return {k: _safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_safe(i) for i in obj]
    if isinstance(obj, uuid.UUID):
        return str(obj)
    return obj

# ── Simple in-memory cache ────────────────────────────────────────────────────
_cache: dict = {}
CACHE_TTL = 60  # seconds

def _cache_get(key: str):
    entry = _cache.get(key)
    if entry and (time.time() - entry["ts"]) < CACHE_TTL:
        return entry["data"]
    return None

def _cache_set(key: str, data):
    _cache[key] = {"ts": time.time(), "data": data}


# ── Lifespan ──────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    await connect_db()
    # Pre-warm subjects + chapters cache so first UI load is instant
    try:
        from app.prep.embedder_v2 import EMBEDDINGS_DIR, _chapter_slug
        pool = get_pool()
        async with pool.acquire() as conn:
            subj_rows = await conn.fetch(
                "SELECT s.id, s.name, COUNT(c.id) AS chapter_count "
                "FROM subjects s LEFT JOIN chapters c ON c.subject_id=s.id "
                "GROUP BY s.id, s.name ORDER BY s.name"
            )
        subjects_data = [dict(r) for r in subj_rows]
        _cache_set("subjects", subjects_data)

        for subj in subjects_data:
            sname = subj["name"]
            async with pool.acquire() as conn:
                rows = await conn.fetch(
                    """SELECT c.id, c.name, c.unit, c.ppt_url,
                              COUNT(DISTINCT t.id) AS topic_count,
                              COUNT(DISTINCT a.id) FILTER (WHERE a.status='approved') AS approved_assets
                       FROM chapters c JOIN subjects s ON s.id=c.subject_id
                       LEFT JOIN topics t ON t.chapter_id=c.id
                       LEFT JOIN assets a ON a.topic_id=t.id
                       WHERE s.name=$1
                       GROUP BY c.id,c.name,c.unit,c.ppt_url ORDER BY c.unit NULLS LAST, c.name""",
                    sname,
                )
            subj_dir = EMBEDDINGS_DIR / sname.replace("/", "_")
            existing_npy = {f.stem for f in subj_dir.glob("*.npy")} if subj_dir.exists() else set()
            chs = []
            for r in rows:
                slug = _chapter_slug(sname, r["name"])
                emb_ready = slug in existing_npy
                chs.append({**dict(r), "id": str(r["id"]),
                             "embeddings_ready": emb_ready,
                             "ready": emb_ready and r["approved_assets"] > 0})
            _cache_set(f"chapters_{sname}", chs)
        print(f"[startup] Cache warmed — {len(subjects_data)} subjects")
        # Pre-load embedding model so first transcript has no delay
        try:
            from app.prep.embedder_v2 import _get_model
            _get_model()
            print("[startup] Embedding model loaded ✓")
        except Exception as me:
            print(f"[startup] Embedding model preload skipped: {me}")
    except Exception as e:
        print(f"[startup] Cache warm-up skipped: {e}")
    yield
    await close_db()


# ── App ───────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Visual Scrapbook v2",
    version="2.0.0",
    description="AI-powered visual teaching assistant — Physics Wallah / Govt Exam Wallah",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(audio_router)


# ── Health ────────────────────────────────────────────────────────────────────

@app.get("/health", tags=["system"])
async def health():
    return {"status": "ok", "version": "2.0.0"}


# ── Subjects & Chapters ───────────────────────────────────────────────────────

@app.get("/api/subjects", tags=["content"])
async def list_subjects():
    """List all subjects with chapter counts."""
    cached = _cache_get("subjects")
    if cached:
        return cached
    pool = get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT s.id, s.name,
                   COUNT(c.id) AS chapter_count
            FROM subjects s
            LEFT JOIN chapters c ON c.subject_id = s.id
            GROUP BY s.id, s.name
            ORDER BY s.name
            """
        )
    result = [dict(r) for r in rows]
    _cache_set("subjects", result)
    return result


@app.get("/api/subjects/{subject}/chapters", tags=["content"])
async def list_chapters(subject: str):
    """List chapters for a subject with readiness status."""
    cache_key = f"chapters_{subject}"
    cached = _cache_get(cache_key)
    if cached:
        return cached

    from app.prep.embedder_v2 import EMBEDDINGS_DIR, _chapter_slug

    pool = get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT c.id, c.name, c.unit, c.ppt_url,
                   COUNT(DISTINCT t.id)  AS topic_count,
                   COUNT(DISTINCT a.id) FILTER (WHERE a.status = 'approved') AS approved_assets
            FROM chapters c
            JOIN subjects s ON s.id = c.subject_id
            LEFT JOIN topics t ON t.chapter_id = c.id
            LEFT JOIN assets a ON a.topic_id = t.id
            WHERE s.name = $1
            GROUP BY c.id, c.name, c.unit, c.ppt_url
            ORDER BY c.unit NULLS LAST, c.name
            """,
            subject,
        )

    # Check all numpy files in one shot (single directory scan)
    subj_dir = EMBEDDINGS_DIR / subject.replace("/", "_")
    existing_npy = set()
    if subj_dir.exists():
        existing_npy = {f.stem for f in subj_dir.glob("*.npy")}

    chapters = []
    for r in rows:
        slug            = _chapter_slug(subject, r["name"])
        embeddings_ready = slug in existing_npy
        chapters.append({
            **dict(r),
            "id":              str(r["id"]),
            "embeddings_ready": embeddings_ready,
            "ready":           embeddings_ready and r["approved_assets"] > 0,
        })
    _cache_set(cache_key, chapters)
    return chapters


# ── Topic & Asset details ─────────────────────────────────────────────────────

@app.get("/api/chapter/{chapter_id}/topics", tags=["content"])
async def get_chapter_topics_endpoint(chapter_id: str):
    """All topics for a chapter with their approved assets."""
    pool = get_pool()
    async with pool.acquire() as conn:
        topics = await conn.fetch(
            """
            SELECT t.id, t.topic_text, t.topic_slug, t.order_index, t.visual_type
            FROM topics t
            WHERE t.chapter_id = $1::uuid
            ORDER BY t.order_index
            """,
            chapter_id,
        )

    result = []
    for topic in topics:
        topic_id = str(topic["id"])
        assets   = await get_approved_assets(topic_id)
        result.append({
            **dict(topic),
            "id":     topic_id,
            "assets": assets,
        })
    return result


@app.get("/api/topic/{topic_id}", tags=["content"])
async def get_topic(topic_id: str):
    """Get topic details + approved assets."""
    topic = await get_topic_by_id(topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="Topic not found")
    assets = await get_approved_assets(topic_id)
    return {**topic, "assets": assets}


@app.get("/api/topic/{topic_id}/assets", tags=["content"])
async def get_topic_assets(topic_id: str):
    """Get approved assets for a topic."""
    return await get_approved_assets(topic_id)


# ── Feedback ──────────────────────────────────────────────────────────────────

@app.post("/api/feedback", tags=["feedback"])
async def post_feedback(payload: dict):
    """
    Save teacher feedback or asset action.

    Payload (all fields optional):
    {
      "session_id":            "uuid",
      "transcript_snippet":    "text...",
      "shown_topic_id":        "uuid",
      "correct_topic_id":      "uuid",    // teacher correction
      "was_correct":           true/false,
      "asset_id":              "uuid",
      "asset_action":          "keep"|"reject",
      "asset_type_suggestion": "map"|"portrait"|"timeline",
      "reject_reason":         "text..."
    }
    """
    await save_feedback(
        session_id=payload.get("session_id"),
        transcript_snippet=payload.get("transcript_snippet"),
        shown_topic_id=payload.get("shown_topic_id"),
        correct_topic_id=payload.get("correct_topic_id"),
        was_correct=payload.get("was_correct"),
        asset_id=payload.get("asset_id"),
        asset_action=payload.get("asset_action"),
        asset_type_suggestion=payload.get("asset_type_suggestion"),
        reject_reason=payload.get("reject_reason"),
    )
    return {"status": "saved"}


# ── Review app endpoints (for content team) ────────────────────────────────────

@app.get("/api/review/pending", tags=["review"])
async def get_pending_assets_for_review(
    subject: str = Query(None),
    chapter: str = Query(None),
):
    """Get pending assets for the review screen."""
    pool = get_pool()
    where_clauses = ["a.status = 'pending'"]
    params = []

    if subject:
        params.append(subject)
        where_clauses.append(f"s.name = ${len(params)}")
    if chapter:
        params.append(chapter)
        where_clauses.append(f"c.name = ${len(params)}")

    where = " AND ".join(where_clauses)

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"""
            SELECT
                a.id, a.source_url, a.cdn_url, a.asset_type,
                a.source, a.license, a.score, a.display_config,
                t.id AS topic_id, t.topic_text, t.topic_slug,
                c.name AS chapter_name,
                s.name AS subject_name
            FROM assets a
            JOIN topics t   ON t.id  = a.topic_id
            JOIN chapters c ON c.id  = t.chapter_id
            JOIN subjects s ON s.id  = c.subject_id
            WHERE {where}
            ORDER BY s.name, c.name, t.order_index, a.score DESC
            """,
            *params,
        )
    return _safe([dict(r) for r in rows])


@app.post("/api/review/asset/{asset_id}", tags=["review"])
async def review_asset(asset_id: str, payload: dict):
    """
    Content team approve or reject an asset.

    Payload: {"action": "approve"|"reject", "reason": "optional text", "type_suggestion": "map|portrait|..."}
    """
    action = payload.get("action", "")
    if action not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="action must be 'approve' or 'reject'")

    new_status = "approved" if action == "approve" else "rejected"
    from app.db.postgres import update_asset_status
    await update_asset_status(
        asset_id=asset_id,
        status=new_status,
        reject_reason=payload.get("reason"),
    )

    # Log the action
    await save_feedback(
        session_id=None,
        transcript_snippet=None,
        shown_topic_id=None,
        correct_topic_id=None,
        was_correct=None,
        asset_id=asset_id,
        asset_action=action,
        asset_type_suggestion=payload.get("type_suggestion"),
        reject_reason=payload.get("reason"),
    )

    return {"status": new_status}


# ── WebSocket: Live Classroom ──────────────────────────────────────────────────

# Fire-and-forget DB writes (logging must never delay the board).
_background_tasks: set[asyncio.Task] = set()


def _run_in_background(coro) -> None:
    async def _guarded():
        try:
            await coro
        except Exception as exc:
            print(f"[ws] background write failed: {exc}")

    task = asyncio.create_task(_guarded())
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


# How the board hears the teacher when streaming ASR is not configured on the server:
#   "chunk"   — upload 7-second recordings to /audio/transcribe (needs Gemini)
#   "browser" — the browser's own speech recognition; transcripts arrive as "speech" messages
FALLBACK_ASR = os.getenv("ASR_FALLBACK", "chunk")


def _show_payload(state: ChapterState, result: MatchResult, source: str | None = None) -> dict:
    """'show' message, built from content already in memory (no DB round-trip)."""
    content = state.content.get(result.topic_id, {})
    payload = {
        "action":     "show",
        "topic_id":   result.topic_id,
        "topic_text": result.topic_text,
        "score":      round(result.score, 3),
        "assets":     content.get("assets", []),
        "summary":    content.get("summary", {}),
        "beat_id":    state.current_beat_id,
        # Which elements of each beat are already visible; the rest appear as they are spoken about
        "revealed":   revealed_for(state, result.topic_id),
    }
    if source:
        payload["source"] = source
    return _safe(payload)


@app.websocket("/ws/live/{session_id}")
async def live_classroom(
    websocket: WebSocket,
    session_id: str,
    subject:      str = Query(...),
    chapter_name: str = Query(...),
):
    """
    Live classroom WebSocket.

    Client → Server messages (plain text or JSON):
      Plain text          = new ASR transcript chunk (5-10 seconds of speech)
      {"action":"reset"}  = reset matching state (same chapter, new session)
      {"action":"force_topic","topic_id":"uuid"} = teacher selects topic manually
      {"action":"force_beat","beat_id":"b2"}     = teacher taps a storyboard beat (shows all of it)
      {"action":"end_session"} = teacher ends class
      "ping"              = heartbeat
      {"action":"audio_start","sample_rate":16000} = mic on; binary frames follow
      <binary>            = 16-bit mono PCM, ~100 ms per frame (streaming ASR)
      {"action":"audio_stop"} = mic off
      {"action":"speech","text":"...","final":false} = transcript from the browser's own
                            speech recognition (interim or final), when "ready" said asr = "browser"

    Server → Client messages (JSON):
      {"action":"ready","topics":[...]}
          Sent once after chapter loads. Each topic carries its assets, summary
          and storyboard, so the board can preload everything before class.

      {"action":"show","topic_id":"...","topic_text":"...","score":0.87,"assets":[...],"beat_id":"b1",
       "revealed":{"b1":[0,2]}}
          Switch the displayed visuals to this topic.

      {"action":"beat","topic_id":"...","beat_id":"b3"}
          Same topic — move the storyboard to this beat.

      {"action":"keep"}
          A text chunk was heard and nothing on the board changes.

      {"action":"reveal","topic_id":"...","beat_id":"b1","parts":[0,2],"latest":2}
          The teacher just spoke about element 2 of that beat (a map pin, a
          timeline event, a table row…). `parts` is everything now visible in it.

      {"action":"transcript","text":"...","final":false}
          What the streaming ASR is hearing (live caption).

      {"action":"asr_fallback","message":"..."}
          Streaming ASR failed — the board should switch to 7-second chunk uploads.

      {"action":"pong"}
          Heartbeat response.

      {"action":"error","message":"..."}
          Server-side error.
    """
    await websocket.accept()

    # ── Load chapter into memory ──────────────────────────────────────────────
    try:
        chapter_state: ChapterState = await load_chapter(subject, chapter_name)
    except FileNotFoundError as e:
        await websocket.send_json({
            "action":  "error",
            "message": str(e),
        })
        await websocket.close()
        return
    except Exception as e:
        await websocket.send_json({
            "action":  "error",
            "message": f"Failed to load chapter: {e}",
        })
        await websocket.close()
        return

    # ── Create live session record ────────────────────────────────────────────
    chapter = await get_chapter_by_name(subject, chapter_name)
    db_session_id: str | None = None
    if chapter:
        db_session_id = await create_live_session(str(chapter["id"]))

    # ── Streaming ASR (None → the board uploads 7-second chunks instead) ─────
    transcriber = create_transcriber()
    audio_queue: asyncio.Queue | None = None
    asr_task: asyncio.Task | None = None

    # Follows the teacher through the storyboard: topic, beat, and element reveals
    follower = Follower(chapter_state)

    async def send_events(events: list[Event]) -> None:
        for event in events:
            if event.kind == "show":
                await websocket.send_json(_show_payload(chapter_state, event.result))
            elif event.kind == "beat":
                await websocket.send_json({
                    "action":   "beat",
                    "topic_id": chapter_state.current_topic_id,
                    "beat_id":  event.beat_id,
                })
            else:
                await websocket.send_json({
                    "action":   "reveal",
                    "topic_id": chapter_state.current_topic_id,
                    "beat_id":  event.beat_id,
                    "parts":    event.parts,
                    "latest":   event.latest,
                })

    async def run_streaming_asr(sample_rate: int, queue: asyncio.Queue) -> None:
        """Consume transcripts for this class and move the board as they arrive."""
        hints = collect_hints(chapter_state.metadata, chapter_state.aliases, chapter_state.content)
        try:
            async for transcript in transcriber.stream(queue, sample_rate, hints):
                await send_events(
                    follower.on_transcript(transcript.text, transcript.final, time.monotonic())
                )
                await websocket.send_json({
                    "action": "transcript", "text": transcript.text, "final": transcript.final,
                })
                if transcript.final and db_session_id:
                    _run_in_background(save_transcript_log(
                        session_id=db_session_id,
                        window_text=transcript.text[-500:],
                        top_topic_id=chapter_state.current_topic_id,
                        top_score=None,
                        shown_topic_id=chapter_state.current_topic_id,
                    ))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"[ws] streaming ASR failed in session {session_id}: {exc}")
            try:
                await websocket.send_json({"action": "asr_fallback", "message": str(exc)[:200]})
            except Exception:
                pass

    async def stop_streaming_asr() -> None:
        nonlocal audio_queue, asr_task
        if audio_queue is not None:
            audio_queue.put_nowait(None)      # lets the provider flush the last words
        if asr_task is not None:
            try:
                await asyncio.wait_for(asr_task, timeout=3)
            except Exception:
                asr_task.cancel()
        audio_queue, asr_task = None, None

    # ── Send "ready" with topic list ──────────────────────────────────────────
    await websocket.send_json({
        "action": "ready",
        "asr":    "stream" if transcriber else FALLBACK_ASR,
        "topics": [
            _safe({
                "topic_id":   m["topic_id"],
                "topic_text": m["topic_text"],
                "order_index": m["order_index"],
                **chapter_state.content.get(m["topic_id"], {}),
            })
            for m in chapter_state.metadata
        ],
    })

    print(f"[ws] Session {session_id} ready — {subject}/{chapter_name}")

    # ── Message loop ──────────────────────────────────────────────────────────
    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                raise WebSocketDisconnect(message.get("code", 1000))

            # ── Mic audio (streaming ASR) ─────────────────────────────────────
            if message.get("bytes") is not None:
                if audio_queue is not None:
                    audio_queue.put_nowait(message["bytes"])
                continue

            raw = message.get("text") or ""

            # ── Heartbeat ─────────────────────────────────────────────────────
            if raw.strip() == "ping":
                await websocket.send_json({"action": "pong"})
                continue

            # ── JSON control messages ─────────────────────────────────────────
            try:
                msg = json.loads(raw)
                if not isinstance(msg, dict):          # "1857" is valid JSON, and a spoken year
                    raise ValueError("not a control message")
                action = msg.get("action", "")

                if action == "audio_start":
                    await stop_streaming_asr()
                    follower.end_utterance()
                    if transcriber:
                        try:
                            sample_rate = int(msg.get("sample_rate") or 16000)
                        except (TypeError, ValueError):
                            sample_rate = 16000
                        audio_queue = asyncio.Queue()
                        asr_task = asyncio.create_task(run_streaming_asr(sample_rate, audio_queue))
                    else:
                        await websocket.send_json({
                            "action": "asr_fallback", "message": "streaming ASR is not configured",
                        })
                    continue

                if action == "audio_stop":
                    await stop_streaming_asr()
                    follower.end_utterance()
                    continue

                if action == "reset":
                    reset_state(chapter_state)
                    follower.reset()
                    chapter_state.transcript_chunks = []   # clear rolling window too
                    await websocket.send_json({"action": "state_reset"})
                    continue

                if action == "force_topic":
                    result = force_topic(chapter_state, msg.get("topic_id", ""))
                    chapter_state.transcript_chunks = []  # clear window so old words don't interfere
                    follower.reset()
                    if result.action == "show":
                        await websocket.send_json(
                            _show_payload(chapter_state, result, source="teacher_override")
                        )
                        # Log feedback
                        if db_session_id:
                            _run_in_background(save_feedback(
                                session_id=db_session_id,
                                transcript_snippet=None,
                                shown_topic_id=result.topic_id,
                                correct_topic_id=result.topic_id,
                                was_correct=True,
                            ))
                    continue

                if action == "speech":
                    # Recognised in the browser; interim results included, like streaming ASR
                    text = str(msg.get("text") or "").strip()
                    if text:
                        await send_events(
                            follower.on_transcript(text, bool(msg.get("final")), time.monotonic())
                        )
                    elif msg.get("final"):
                        follower.end_utterance()       # the sentence ended with nothing more heard
                    continue

                if action == "force_beat":
                    beat_id = str(msg.get("beat_id", ""))
                    force_beat(chapter_state, beat_id)
                    follower.hold()                    # what was just said must not move the board back
                    shown = reveal_all(chapter_state, beat_id)   # picked by hand → show all of it
                    if shown:
                        await send_events([shown])
                    continue

                if action == "end_session":
                    if db_session_id:
                        await end_live_session(db_session_id)
                    await websocket.send_json({"action": "session_ended"})
                    break

                continue   # unknown JSON action — ignore

            except (json.JSONDecodeError, ValueError):
                pass   # not JSON — treat as transcript chunk

            # ── ASR transcript chunk ──────────────────────────────────────────
            chunk = raw.strip()
            if not chunk:
                continue

            # A finished piece of speech (7-second chunk mode, or typed in debug mode)
            events = follower.on_transcript(chunk, True, time.monotonic())
            await send_events(events)
            if not events:
                await websocket.send_json({"action": "keep"})   # heard it; nothing changes

            # Log it (after sending, and off the hot path)
            if db_session_id:
                _run_in_background(save_transcript_log(
                    session_id=db_session_id,
                    window_text=chunk[-500:],   # truncate for storage
                    top_topic_id=chapter_state.current_topic_id,
                    top_score=None,
                    shown_topic_id=chapter_state.current_topic_id,
                ))

    except WebSocketDisconnect:
        print(f"[ws] Client disconnected — session {session_id}")
    except Exception as exc:
        print(f"[ws] Error in session {session_id}: {exc}")
        try:
            await websocket.send_json({"action": "error", "message": str(exc)})
        except Exception:
            pass
    finally:
        if asr_task is not None:
            asr_task.cancel()
        if db_session_id:
            try:
                await end_live_session(db_session_id)
            except Exception:
                pass
