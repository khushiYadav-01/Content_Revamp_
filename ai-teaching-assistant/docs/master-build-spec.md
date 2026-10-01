# AI Teaching Assistant — Master Build Specification

**Physics Wallah — Government Wallah**  
**Date:** September 23, 2026  
**Version:** Final

---

## 1. What We Are Building

An AI-powered teaching companion that:

1. **Before class** — reads the teacher's syllabus, PPT, and books, and pre-builds a "scrapbook" of visuals (images, maps, timelines, historical facts, relatable examples) organised by concept.
2. **During class** — listens to the teacher live, understands what concept is currently being explained, and automatically displays matching visual content on screen — no manual slide changes.
3. **When content is missing locally** — falls back to ready-made content APIs (Tavily, Wikimedia, Unsplash, Mapbox) to fetch relevant text/images on the fly.
4. **Over time** — learns from teacher/student feedback to improve future matching accuracy.

### Core Design Principle

> **Heavy AI reasoning happens OFFLINE (before class). Live class only does FAST DATABASE SEARCH (no LLM in the critical path), except for rare fallback cases.**

---

## 2. Architecture — 3 Phases

| Phase | When | What happens |
|-------|------|-------------|
| **A — Offline Prep** | Before class | PPT/PDF → LLM concept breakdown → Embeddings → ChromaDB + Postgres |
| **B — Live Classroom** | During class | Whisper ASR → rolling window embed → vector search (no LLM) → WebSocket → React UI |
| **C — Feedback Loop** | After class (batch) | Teacher marks "Wrong" → Postgres log → weekly LLM review → improved trigger phrases → ChromaDB updated |

The Vector DB and Relational DB are always linked by the same `concept_id` (UUID).

---

## 3. Final Architecture Decisions

| Decision | Final Approach |
|----------|---------------|
| Vector DB structure | ONE single collection (`all_concepts`) — no separate "daily focus" index |
| Content tagging | Subject-level tag only (e.g. History, Geography) — no chapter/date tagging |
| Content sourcing | Ready-made APIs only — Tavily, Wikimedia Commons, Unsplash, Mapbox/Leaflet. **No manual web scraping anywhere.** |
| LLM provider | OpenAI, via the user's existing key + custom base URL |

---

## 4. Technology Stack

| Layer | Technology | Purpose |
|-------|-----------|---------|
| PPT/PDF Parsing | python-pptx, PyMuPDF | Extract raw text |
| Content Intelligence (offline) | OpenAI gpt-4o (custom base URL) | Concept breakdown, subject tagging, examples |
| Embeddings | OpenAI text-embedding-3-small | Text to searchable vectors |
| Vector Database | ChromaDB (MVP) → Qdrant (scale) | Fast semantic search, single collection |
| Relational Database | PostgreSQL via Supabase | Metadata, assets, feedback logs |
| Speech-to-Text | OpenAI whisper-1 | Transcribe live teacher speech |
| Fallback LLM | OpenAI gpt-4o-mini | Fast query understanding (rare fallback) |
| Text/facts sourcing | Tavily API | Ready-made search, no scraping |
| Image sourcing | Wikimedia Commons API, Unsplash API | Licensed, ready-made images |
| Map sourcing | Mapbox / Leaflet.js | Pre-built map data, no scraping needed |
| Real-Time Communication | WebSocket via FastAPI | Backend to frontend live events |
| Backend Framework | FastAPI (Python) | Orchestrates all logic |
| Frontend | React + Framer Motion + Tailwind CSS | Scrapbook-style animated UI |

---

## 5. Complete Folder Structure

```
ai-teaching-assistant/
  backend/
    app/
      main.py                  ← FastAPI app + WebSocket endpoint
      llm_client.py            ← Single shared OpenAI client (MUST use everywhere)
      prep/
        extractor.py           ← PPTX/PDF text extraction
        llm_processor.py       ← GPT-4o concept breakdown
        embedder.py            ← text-embedding-3-small
      sourcing/
        text_search.py         ← Tavily API
        wikimedia.py           ← Wikimedia Commons API
        unsplash.py            ← Unsplash API
        maps.py                ← Mapbox config builder
        content_fetcher.py     ← Combined fetcher (routes by visual_type)
      live/
        asr_stream.py          ← Whisper STT
        matcher.py             ← Subject-filtered vector search + debounce
        fallback.py            ← gpt-4o-mini + Tavily/Wikimedia live fallback
      db/
        vector_store.py        ← ChromaDB wrapper (one collection: all_concepts)
        postgres.py            ← async databases + SQLAlchemy DDL
        schema.sql             ← Raw SQL for Supabase manual setup
      feedback/
        routes.py              ← POST /feedback, GET /feedback/stats
    scripts/
      verify_llm_access.py     ← Run first to confirm API connectivity
      run_prep_pipeline.py     ← CLI: --file lecture.pptx --subject History
      weekly_feedback_review.py ← Batch job: improve trigger phrases
    requirements.txt
    .env                       ← API keys (never commit)
  frontend/
    src/
      components/
        ScrapbookCard.jsx      ← Main animated card (rotation, tape, pin)
        MapView.jsx            ← react-map-gl with Mapbox geocoding
        Timeline.jsx           ← Vertical stagger timeline
        FeedbackButton.jsx     ← ✓ Correct / ✗ Wrong buttons
      hooks/
        useWebSocket.js        ← WebSocket hook + concept detail fetcher
      App.jsx                  ← Root app: subject selector, empty state, footer
      index.css                ← Scrapbook CSS (paper texture, tape, pin)
    package.json
    vite.config.js             ← Proxy /api and /ws to :8000
    tailwind.config.js         ← Kalam font, kraft colors, scrapbook shadows
    .env                       ← VITE_MAPBOX_TOKEN etc.
  docs/
    master-build-spec.md       ← This document
```

---

## 6. Setup Instructions

### Step 0 — Environment

```bash
# 1. Fill in backend/.env
OPENAI_API_KEY=your_key
OPENAI_BASE_URL=https://your-proxy/v1
POSTGRES_URL=postgresql+asyncpg://...
TAVILY_API_KEY=...
UNSPLASH_ACCESS_KEY=...
MAPBOX_ACCESS_TOKEN=...

# 2. Install Python dependencies
cd backend
pip install -r requirements.txt

# 3. Verify LLM access
python -m scripts.verify_llm_access
```

### Step 1 — Database Setup

```bash
# Create Postgres tables (Supabase SQL Editor or direct)
psql $POSTGRES_URL < app/db/schema.sql
# OR from Python:
python -c "from app.db.postgres import init_db; init_db()"
```

### Step 2 — Run Prep Pipeline (offline, before class)

```bash
python -m scripts.run_prep_pipeline --file lecture.pptx --subject "History"
``` 

### Step 3 — Start Backend

```bash
uvicorn app.main:app --reload --port 8000
```

### Step 4 — Start Frontend

```bash
cd frontend
npm install
npm run dev
# Open http://localhost:5173
```

### Step 5 — Weekly Feedback Review (after class)

```bash
cd backend
python -m scripts.weekly_feedback_review
```

---

## 7. Key Rules (for any future developer)

- **Always import `client` from `app/llm_client.py`** — never instantiate `OpenAI()` anywhere else.
- **No LLM calls in the live matching hot path** — only vector similarity search + debounce.
- **Never write manual web-scraping code** — all external content comes through Tavily, Wikimedia, Unsplash, Mapbox.
- **Only ONE Vector DB collection** (`all_concepts`), tagged by Subject only.
- **Debounce**: require 2 consecutive matching windows before switching the displayed card.
- **Use gpt-4o for prep** (quality), **gpt-4o-mini for live fallback** (speed).
- **Design is not optional** — the scrapbook feel comes from frontend animation/styling.
- **Test each phase in isolation** before wiring everything together.

---

## 8. Testing Checklist

- [ ] Upload one real PPT, run the full prep pipeline end-to-end
- [ ] Confirm concepts, embeddings, and assets (from Wikimedia/Unsplash/Tavily) are all saved correctly
- [ ] Simulate/speak through the lecture; confirm correct cards appear within ~2 seconds
- [ ] Test the fallback path with off-script speech
- [ ] Test the feedback button and confirm it logs correctly

## 9. Scale Steps (after MVP)

1. Migrate `app/db/vector_store.py` from ChromaDB to Qdrant (same function signatures)
2. Automate the prep pipeline for multiple subjects/lectures in batch
3. Add caching for content-sourcing API calls (avoid re-fetching the same image/fact)
