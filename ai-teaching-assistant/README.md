# AI Teaching Assistant — Visual Scrapbook
> **Physics Wallah — Government Exam Wallah**  
> Teacher jo bolta hai, us topic ke visuals automatically screen pe aa jaate hain — koi manual slide change nahi.

---

## Project Goal

Class ko boring text se hatakar ek aisa experience dena jahan teacher jaise hi kisi topic par bolta hai, us topic ke visuals (images, maps, portraits, timelines) screen par scrapbook style mein aa jayein. Sirf wahi content dikhega jo PPT + topic list mein hai.

---

## Architecture Overview

```
Subject > Chapter > Topic (hierarchy)
     ↓
Stage 1: Sheet Sync       — Topic list sheet se hierarchy Postgres mein
Stage 2: Slides Ingest    — Google Slides se text extract, topics se map
Stage 3: Enrichment       — Gemini: aliases, sample lines, visual queries
         Visual Pack      — SerpAPI → Wikimedia → Gemini Vision scoring
         Review Screen    — Content team: Keep / Reject
Stage 4: Live Class       — numpy in-memory matching, WebSocket, scrapbook UI
Stage 5: Learning Loop    — Nightly feedback review, eval, safe apply
```

Full architecture: `docs/architecture.md`

---

## Two Source Sheets

| Sheet | ID | Contains |
|---|---|---|
| Master Sheet | `1B4eGciF_P5WKMv9m4dKQYxCRPW4WSx3QrVSOebYkBHg` | Subject-wise PPT links |
| Topic List Sheet | `1rg1WVLGYGYAzo5CycRrFQkmWJjlZknOviITEroE6Ats` | Subject, Chapter, Topics, Unit |

Topic List Sheet tabs: `History`, `Polity`, `Geography` (more added later)  
Columns used: **Topic Name** = Chapter, **Details of the Topic** = actual topics (comma-separated)

---

## Quick Start

### Step 0 — Prerequisites

```bash
# Python 3.11+
# Node 18+
# PostgreSQL (Supabase)
```

### Step 1 — Clone & Setup

```bash
cd ai-teaching-assistant/backend

# Copy env file and fill all keys
cp .env.example .env
# Edit .env — see "API Keys Required" section below

pip install -r requirements.txt
```

### Step 2 — Fresh Database Setup

```bash
# Drop old tables and create new schema
python -m scripts.init_fresh_db
```

### Step 3 — Sheet Sync (Topic Hierarchy)

```bash
# Reads Topic List Sheet → builds Subject > Chapter > Topic in Postgres
python -m scripts.sheet_sync --subject History
```

### Step 4 — Slides Ingest (one chapter at a time)

```bash
# Downloads PPT, extracts slides, maps to topics
python -m scripts.slides_ingest --subject History --chapter "Gandhian Era First Phase"
```

### Step 5 — Topic Enrichment

```bash
# Gemini generates aliases, sample lines, visual queries
python -m scripts.enrichment --subject History --chapter "Gandhian Era First Phase"
```

### Step 6 — Embeddings

```bash
# multilingual-e5-large embeddings + numpy .npy file per chapter
python -m scripts.embed_chapter --subject History --chapter "Gandhian Era First Phase"
```

### Step 7 — Visual Pack

```bash
# SerpAPI (primary) + Wikimedia (fallback) + Gemini Vision scoring
python -m scripts.build_visuals --subject History --chapter "Gandhian Era First Phase"
```

### Step 8 — Review Screen (Content Team)

```bash
cd frontend
npm install
npm run dev
# Open http://localhost:5173/review
# Keep ✓ / Reject ✗ each visual candidate
```

### Step 8b — Storyboard

Run after the review, so approved images can be placed on the board.

```bash
# Gemini plans 4-6 "beats" per topic: map, timeline, comparison, flow, key facts, images
python -m scripts.build_storyboard --subject History --chapter "Gandhian Era First Phase"

# After approving more images, rebuild
python -m scripts.build_storyboard --subject History --chapter "Gandhian Era First Phase" --overwrite

# See what each topic got
python -m scripts.build_storyboard --subject History --chapter "Gandhian Era First Phase" --status
```

In class the board shows one beat at a time and moves to the beat whose trigger
words the teacher says; the teacher can also tap a beat or use ← / → (or a clicker).
Preview the board without a backend at `http://localhost:5173/demo`.

### The board follows the teacher

In class the board behaves like an explainer video that follows the narration (`backend/app/live/follow.py`):

- **No announcement needed.** "Ab hum X padhenge" still switches at once, but the topic also changes
  when the teacher says its name, or two words that belong only to that topic, within 15 seconds.
- **The right beat.** The board moves to the beat most of the spoken words belong to.
- **Piece by piece.** Every beat has `parts`: for each element (map pin, timeline event, table row,
  step, fact) the words that reveal it. The element appears when one of them is spoken; on a map the
  camera flies to the place. Tapping a beat, or using the arrow keys, shows all of it.

Storyboards built before `parts` existed still work: place names, years and the first cell of a row
are used automatically. Re-run `scripts.build_storyboard --overwrite` to get keys written for each fact.

**Try it without a database or Google account:** `python scripts/demo_server.py` in `backend`,
`npm run dev:demo` in `frontend`, then open `http://localhost:5173/?debug=1` and type what the
teacher would say.

## Live speech-to-text (streaming)

In class the mic is streamed to the server as raw PCM over the class WebSocket and
transcribed with Google Cloud Speech-to-Text v2. Matching runs on the interim
transcripts, so the board moves while the teacher is still mid-sentence.

```bash
# backend/.env
ASR_PROVIDER=google          # "chunk" = old path (7-second uploads transcribed by Gemini)
ASR_STREAM_LOCATION=global   # "us" / "eu" for chirp_3
ASR_STREAM_MODEL=long
ASR_STREAM_LANGUAGES=hi-IN
```

Needs the **Cloud Speech-to-Text API** enabled on the GCP project, usable by the same
service account. If streaming can't start or fails mid-class, the board switches to the
chunk path by itself. A Hindi model writes in Devanagari, so topic aliases should include
Devanagari spellings — re-run `scripts.enrichment --overwrite` for chapters enriched earlier.

### Step 9 — Upload Approved Assets

```bash
# Upload to Supabase Storage, get CDN URLs
python -m scripts.storage_sync --subject History --chapter "Gandhian Era First Phase"
```

### Step 10 — Start Live Server

```bash
cd backend
uvicorn app.main:app --reload --port 8000
```

### Step 11 — Live Classroom UI

```bash
cd frontend
npm run dev
# Open http://localhost:5173
# Select Subject + Chapter → "Ready" → Start teaching
```

---

## API Keys Required

| Key | Where to get | .env variable |
|---|---|---|
| Google Service Account | Google Cloud Console | `GOOGLE_APPLICATION_CREDENTIALS` |
| Gemini / Vertex AI | Google Cloud Console | `VERTEX_PROJECT_ID`, `VERTEX_LOCATION` |
| SerpAPI ⭐ primary images | [serpapi.com](https://serpapi.com) | `SERPAPI_KEY` |
| Supabase URL | [supabase.com](https://supabase.com) | `SUPABASE_URL` |
| Supabase Service Key | Supabase Dashboard → Settings → API | `SUPABASE_SERVICE_KEY` |
| Mapbox Token | [mapbox.com](https://mapbox.com) | `MAPBOX_ACCESS_TOKEN` |
| Wikimedia Commons | No key needed | — |
| PostgreSQL | Supabase connection string | `POSTGRES_URL` |

---

## .env Template

```env
# ── Gemini / Vertex AI ────────────────────────────────────────────────────────
VERTEX_PROJECT_ID=your_project_id
VERTEX_LOCATION=us-central1
GOOGLE_APPLICATION_CREDENTIALS=credentials/service-account-key.json
GEMINI_MODEL=gemini-2.5-flash
GEMINI_ASR_MODEL=gemini-2.5-flash

# ── Embeddings (local, no API key needed) ────────────────────────────────────
LOCAL_EMBEDDING_MODEL=intfloat/multilingual-e5-large

# ── Google Sheets ─────────────────────────────────────────────────────────────
GOOGLE_SERVICE_ACCOUNT_KEY_PATH=credentials/service-account-key.json
MASTER_SHEET_ID=1B4eGciF_P5WKMv9m4dKQYxCRPW4WSx3QrVSOebYkBHg
TOPIC_LIST_SHEET_ID=1rg1WVLGYGYAzo5CycRrFQkmWJjlZknOviITEroE6Ats

# ── Database ──────────────────────────────────────────────────────────────────
POSTGRES_URL=postgresql+asyncpg://...

# ── Supabase Storage ──────────────────────────────────────────────────────────
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_SERVICE_KEY=your_service_role_key
SUPABASE_BUCKET=visual-assets

# ── Image Search ──────────────────────────────────────────────────────────────
SERPAPI_KEY=your_serpapi_key

# ── Maps ──────────────────────────────────────────────────────────────────────
MAPBOX_ACCESS_TOKEN=your_mapbox_token

# ── Misc ──────────────────────────────────────────────────────────────────────
PPT_DOWNLOAD_DIR=downloads
```

---

## Project Structure

```
ai-teaching-assistant/
├── backend/
│   ├── app/
│   │   ├── db/
│   │   │   ├── postgres.py          — DB connection + queries
│   │   │   └── schema.sql           — Fresh schema (subjects→chapters→topics)
│   │   ├── live/
│   │   │   ├── asr_stream.py        — Gemini streaming ASR
│   │   │   ├── matcher_v2.py        — numpy in-memory matching
│   │   │   └── prefetch.py          — Chapter data loader
│   │   ├── prep/
│   │   │   ├── sheet_sync.py        — Google Sheets reader
│   │   │   ├── slides_ingest.py     — Google Slides extractor + topic mapper
│   │   │   ├── enrichment.py        — Gemini aliases + sample lines
│   │   │   ├── embedder_v2.py       — multilingual-e5 embeddings
│   │   │   ├── visual_builder.py    — SerpAPI + Wikimedia + Gemini Vision
│   │   │   ├── map_builder.py       — Mapbox custom layers
│   │   │   └── storage_sync.py      — Supabase Storage upload
│   │   └── main.py                  — FastAPI app
│   ├── scripts/
│   │   ├── init_fresh_db.py         — Drop old + create new schema
│   │   ├── sheet_sync.py            — CLI: run sheet sync
│   │   ├── slides_ingest.py         — CLI: run slides ingest
│   │   ├── enrichment.py            — CLI: run enrichment
│   │   ├── embed_chapter.py         — CLI: run embeddings
│   │   ├── build_visuals.py         — CLI: run visual pack
│   │   ├── storage_sync.py          — CLI: upload approved assets
│   │   └── learning_jobs.py         — Nightly cron job
│   ├── embeddings/                  — numpy .npy files per chapter
│   ├── downloads/                   — temporary PPT downloads
│   ├── credentials/
│   │   └── service-account-key.json
│   ├── requirements.txt
│   └── .env
├── frontend/
│   ├── src/
│   │   ├── pages/
│   │   │   ├── LiveClass.jsx        — Scrapbook UI + topic panel
│   │   │   └── Review.jsx           — Keep/Reject review screen
│   │   └── components/
│   ├── public/
│   └── vite.config.js
└── docs/
    ├── architecture.md              — Full architecture (this document)
    └── master-build-spec.md         — Original spec
```

---

## Technology Stack

| Layer | Technology |
|---|---|
| ASR | Gemini 2.5 Flash (Vertex AI) |
| Embeddings | multilingual-e5-large (local, ~1GB, free) |
| Live matching | numpy in-memory (chapter vectors only, no DB call) |
| Image search | **SerpAPI** (primary) → Wikimedia Commons (fallback) |
| Vision scoring | Gemini Vision |
| Maps | Mapbox custom layers |
| Asset storage | Supabase Storage + CDN |
| Main DB | PostgreSQL (Supabase) |
| Backend | FastAPI + WebSocket |
| Frontend | React + Vite + Tailwind + IndexedDB |

---

## Expected Accuracy

| Setup | Accuracy |
|---|---|
| Old (MiniLM + ChromaDB + 5-10s window) | ~60-75% |
| New (multilingual-e5 + numpy + 30-40s window) | ~85-92% |
| New + slide-change signal | ~95-98% |

---

## Build Order (Pilot first)

Run **one chapter of History** end-to-end first. Verify. Then scale to more chapters and subjects.

1. `init_fresh_db` — fresh schema
2. `sheet_sync` — hierarchy in Postgres
3. `slides_ingest` — slides mapped to topics
4. `enrichment` — aliases + sample lines
5. `embed_chapter` — multilingual-e5 embeddings
6. `build_visuals` — SerpAPI + Wikimedia + scoring
7. `storage_sync` — Supabase upload
8. `review_app` — Keep/Reject
9. `build_storyboard` — per-topic storyboard (map, timeline, table, flow, facts, approved images)
10. `live_server_v2` — WebSocket matching
10. `classroom_ui_v2` — React scrapbook
11. `learning_jobs` — nightly loop

---

## Notes

- **India maps**: Sirf Survey of India approved ya Mapbox custom layers. AI-generated maps kabhi nahi.
- **Copyright**: SerpAPI results ka license check karo. Wikimedia = safe (open license). Supabase mein apni copy rakho, kabhi hotlink mat karo.
- **Batch (Daksh/Drona)**: Visuals topic_id se jude hain, batch se nahi. Ek baar banao, sabke liye kaam karta hai.
- **Blank > Wrong**: Agar system confident nahi hai toh screen blank rahegi. Galat visual se blank behtar hai.

// 1st prompt
Run Pipeline — Prehistoric Age, Indus Valley Civilization
bash

cd ai-teaching-assistant/backend
Step 1 — Sheet Sync (sirf agar chapters DB mein nahi hain)

bash

python -m scripts.sheet_sync --subject History --skip-ppt-urls
Step 2 — Enrichment (skip if already done)

bash

python -m scripts.enrichment --subject History --chapter "Prehistoric Age,Indus Valley Civilization" --status
# Agar 9/9 enriched dikhe → skip
python -m scripts.enrichment --subject History --chapter "Prehistoric Age,Indus Valley Civilization"
Step 3 — Embeddings (skip if .npy file exists)

bash

python -m scripts.embed_chapter --subject History --chapter "Prehistoric Age,Indus Valley Civilization" --info
# Agar Shape: (9, 384) dikhe → skip
python -m scripts.embed_chapter --subject History --chapter "Prehistoric Age,Indus Valley Civilization"
Step 4 — Build Visuals (skip if 72 assets already pending/approved)

bash

python -m scripts.build_visuals --subject History --chapter "Prehistoric Age,Indus Valley Civilization" --status
# Agar Pend/Appr > 0 dikhe → skip
python -m scripts.build_visuals --subject History --chapter "Prehistoric Age,Indus Valley Civilization" --skip-scoring
Step 5 — Storage Upload

bash

python -m scripts.storage_sync --subject History --chapter "Prehistoric Age,Indus Valley Civilization" --status approved
Step 6 — Start Servers

bash

# Terminal 1 — Backend
uvicorn app.main:app --reload --port 8000

# Terminal 2 — Frontend
cd ai-teaching-assistant
cd frontend
npm run dev
Open: http://localhost:5173

Note: Is chapter ka pipeline already complete hai (9 topics, 72 visuals, embeddings ready). Sirf Step 6 run karo aur seedha use karo.

