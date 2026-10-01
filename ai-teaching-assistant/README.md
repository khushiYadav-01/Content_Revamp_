# AI Teaching Assistant

> **Physics Wallah — Government Wallah**  
> Automatically displays matching visual content as the teacher speaks — no manual slide changes.

---

## Quick Start

### 1. Backend

```bash
cd backend

# Copy and fill in your keys
cp .env .env.local   # edit OPENAI_API_KEY, OPENAI_BASE_URL, POSTGRES_URL, etc.

pip install -r requirements.txt

# Verify LLM connectivity first
python -m scripts.verify_llm_access

# Create Postgres tables
python -c "from app.db.postgres import init_db; init_db()"

# Run offline prep pipeline on a lecture PPT
python -m scripts.run_prep_pipeline --file path/to/lecture.pptx --subject "History"

# Start the API server
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend

```bash
cd frontend

# Set your Mapbox public token
echo "VITE_MAPBOX_TOKEN=your_token" >> .env

npm install
npm run dev
# → http://localhost:5173
```

### 3. Weekly feedback review (cron job)

```bash
cd backend
python -m scripts.weekly_feedback_review
```

---

## Architecture

```
Teacher speaks → Whisper ASR → Rolling window embed
→ ChromaDB vector search (subject-filtered, no LLM)
→ Debounce (2 consecutive windows)
→ WebSocket → React Scrapbook UI
→ Teacher taps "Wrong" → feedback_logs → weekly LLM review → improved phrases
```

See [`docs/master-build-spec.md`](docs/master-build-spec.md) for full specification.

---

## API Keys Required

| Key | Where to get |
|-----|-------------|
| `OPENAI_API_KEY` + `OPENAI_BASE_URL` | Your organisation's proxy |
| `POSTGRES_URL` | [Supabase](https://supabase.com) free tier |
| `TAVILY_API_KEY` | [tavily.com](https://tavily.com) |
| `UNSPLASH_ACCESS_KEY` | [unsplash.com/developers](https://unsplash.com/developers) |
| `MAPBOX_ACCESS_TOKEN` | [mapbox.com](https://mapbox.com) |
| Wikimedia Commons | No key required |

---

## Project Structure 

```
ai-teaching-assistant/
  backend/          Python / FastAPI
  frontend/         React + Vite + Tailwind CSS
  docs/             Full build specification
```
