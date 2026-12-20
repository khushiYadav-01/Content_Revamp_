"""
scripts/demo_server.py
───────────────────────
Local demo backend: the real class WebSocket and the real matching code, on a
sample chapter read from scripts/demo_chapter.json.

Needs no database, no Google credentials and no embedding model, so the board
can be tried on any machine:

    python scripts/demo_server.py          # serves http://localhost:8010
    (frontend)  npm run dev:demo           # open http://localhost:5173/?debug=1

There is no speech-to-text here. Use the "type what the teacher says" box
(?debug=1) or tap topics and beats.
"""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import app.main as main
from app.live.beats import build_beat_index, ensure_parts
from app.live.matcher_v2 import ChapterState, build_topic_patterns

DEMO = json.loads((Path(__file__).parent / "demo_chapter.json").read_text(encoding="utf-8"))


async def load_demo_chapter(subject: str, chapter_name: str) -> ChapterState:
    """A fresh ChapterState per class, built from the JSON instead of Postgres + .npy files."""
    topics   = DEMO["topics"]
    metadata = [{"topic_id": t["topic_id"], "topic_slug": t["topic_id"],
                 "topic_text": t["topic_text"], "order_index": i} for i, t in enumerate(topics)]
    aliases  = {t["topic_id"]: [a.lower() for a in t["aliases"]] for t in topics}
    content  = {t["topic_id"]: {"assets": [], "summary": {"summary": t["summary"]},
                                "storyboard": ensure_parts(t["storyboard"])} for t in topics}
    return ChapterState(
        subject=subject, chapter_name=chapter_name,
        matrix=np.zeros((len(topics), 4), dtype=np.float32),   # unused: embedding fallback is off
        metadata=metadata, aliases=aliases,
        topic_patterns=build_topic_patterns(metadata, aliases),
        content=content,
        beat_index={tid: build_beat_index(c["storyboard"]) for tid, c in content.items()},
    )


async def no_db_chapter(subject: str, chapter_name: str):
    return None        # no chapter row → the class is not logged anywhere


# Swap the three things that need outside services; everything else is the real code.
main.load_chapter        = load_demo_chapter
main.get_chapter_by_name = no_db_chapter
main.create_transcriber  = lambda: None

demo = FastAPI(title="Visual Scrapbook — demo backend")
demo.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@demo.get("/api/subjects")
async def subjects():
    return [{"id": "demo", "name": DEMO["subject"], "chapter_count": 1}]


@demo.get("/api/subjects/{subject}/chapters")
async def chapters(subject: str):
    return [{"id": "demo-chapter", "name": DEMO["chapter"], "unit": None, "ppt_url": None,
             "topic_count": len(DEMO["topics"]), "approved_assets": 0,
             "embeddings_ready": True, "ready": True}]


@demo.post("/api/feedback")
async def feedback(payload: dict):
    return {"status": "ignored (demo)"}


demo.add_api_websocket_route("/ws/live/{session_id}", main.live_classroom)

if __name__ == "__main__":
    # 8010, so it never collides with the real backend on 8000
    uvicorn.run(demo, host="127.0.0.1", port=int(os.getenv("PORT", "8010")), log_level="warning")
