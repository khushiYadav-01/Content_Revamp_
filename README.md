# 🖍️ Live Lecture Board

> Real-time lecture companion that listens to a teacher's live speech and displays the matching syllabus content — no script required, no distraction shown.

Built for classrooms preparing students for Indian government exams, where the same topic gets taught differently every time — and where a teacher's asides, anecdotes, and classroom management chatter should **never** show up on screen.

---

## Table of Contents

- [Why this exists](#why-this-exists)
- [How it works](#how-it-works)
- [Architecture](#architecture)
- [Tech stack](#tech-stack)
- [Getting started](#getting-started)
- [Project structure](#project-structure)
- [Configuration](#configuration)
- [How matching works](#how-matching-works)
- [Known limitations](#known-limitations)
- [Roadmap](#roadmap)
- [Contributing](#contributing)

---

## Why this exists

Most "AI whiteboard" demos work by asking an LLM to generate board content live, from scratch, on every sentence. That's slow (multi-second latency per chunk) and unreliable for exam-prep content, where accuracy matters more than creativity.

This project takes a different approach: **prepare the content once, offline, from the actual PPT — then just match live speech against it.** No live generation, no hallucinated facts, and (because matching is just vector math) latency low enough to feel instant.

It specifically handles three real classroom problems most naive implementations miss:

- 🗣️ **Short fragments** — teachers speak in 3–7 word bursts, not full sentences
- 🔤 **Code-switching** — Hindi, English, and Hinglish mixed mid-sentence
- 🙅 **Off-topic speech** — anecdotes, "sab shaant ho jao", exam tips — none of which should trigger a card

---

## How it works

```mermaid
flowchart LR
    A[Teacher speaks] --> B[Speech-to-text]
    B --> C[BGE-M3 embedding]
    C --> D{Off-topic gate}
    D -->|syllabus content| E{Topic match + confidence gates}
    D -->|casual talk| F[Nothing shown]
    E -->|confident match| G[Topic state machine]
    E -->|unclear| F
    G -->|confirmed new topic| H[Push content to board]
    G -->|same topic / not yet confirmed| F
```

1. **Offline, once per PPT:** Gemini reads each slide and writes a summary plus 15–20 natural-language variants of how a teacher might explain it (English, Hindi, Hinglish). Each variant is embedded separately with BGE-M3 and stored in ChromaDB, alongside ready-to-display content (key points, images, diagrams).
2. **Live, during class:** every ~3 seconds of speech is embedded and checked against an "off-topic" reference set first — if it looks more like casual talk than syllabus content, nothing happens. If it passes, it's matched against topics, and only a topic that's matched **confidently and consistently across consecutive chunks** gets pushed to the board — so one stray match never flickers the UI.

---

## Architecture

```
┌─────────────────────────┐         ┌──────────────────────────────┐
│   OFFLINE: Prep Pipeline  │         │   RUNTIME: Live Matching       │
│   (run once per PPT)      │         │   (runs during class)          │
├─────────────────────────┤         ├──────────────────────────────┤
│ Gemini → summary +         │         │ Mic → speech chunk              │
│ trigger phrases             │         │ Chunk → BGE-M3 vector           │
│ (EN + HI + Hinglish)        │         │ Off-topic gate                  │
│                              │         │ 2-level topic match             │
│ BGE-M3 → embeddings          │         │ 3-gate confidence classifier    │
│ (one per trigger phrase)    │         │ State machine (debounce + once) │
│                              │         │ Confirmed topic → push content  │
│ Store in ChromaDB            │         │ to UI                           │
└─────────────────────────┘         └──────────────────────────────┘
```

**Why offline prep + live matching, instead of live generation:**

| | Live LLM generation | This project (match, don't generate) |
|---|---|---|
| Latency per chunk | Seconds (model has to write new text) | Milliseconds (vector search only) |
| Content accuracy | Can hallucinate/drift from source material | Fixed at prep time, reviewable before class |
| Handles off-topic speech | Only if explicitly prompted for it every time | Built into the matching pipeline (off-topic gate) |

---

## Tech stack

| Layer | Tool | Why |
|---|---|---|
| Frontend | HTML/CSS/vanilla JS | No build step, single file, runs anywhere |
| Backend | **FastAPI** (Python) | Serves frontend + runs matching pipeline in one process |
| Speech-to-text | Gemini / browser `SpeechRecognition` | Handles Hindi+English mixed speech |
| Embeddings | **BGE-M3** (BAAI) | Multilingual (100+ languages incl. Hindi), dense+sparse in one model |
| Vector store | **ChromaDB** | Metadata filtering for 2-level topic routing |
| Prep-time content generation | **Gemini** | Reads PPT slides, writes trigger phrases + summaries |

---

## Getting started

### Prerequisites
- Python 3.10+
- A Gemini API key ([aistudio.google.com/apikey](https://aistudio.google.com/apikey) — free tier available)

### Installation

```bash
git clone <your-repo-url>
cd live-lecture-board

python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate

pip install -r requirements.txt
```

### Configure

```bash
cp .env.example .env
# then edit .env and add your GEMINI_API_KEY
```

### Prepare a PPT (run once per deck)

```bash
python app/prep/run_prep.py --ppt "Gandhi Era.pptx"
```

This reads the slides, generates topic summaries + trigger phrases + display content, embeds everything with BGE-M3, and stores it in `chroma_db/`.

### Run

```bash
uvicorn app.main:app --reload --port 3000
```

Open **http://localhost:3000** in Chrome.

---

## Project structure

```
live-lecture-board/
├── app/
│   ├── main.py                  # FastAPI app — serves frontend + matching endpoint
│   ├── prep/
│   │   ├── llm_processor.py     # Gemini: slide → summary + trigger phrases + display_content
│   │   ├── embedder.py          # BGE-M3 embedding logic
│   │   └── run_prep.py          # prep pipeline entry point
│   ├── runtime/
│   │   ├── stt.py                # speech → text
│   │   ├── matcher.py             # classify_chunk() — the 3-gate matching logic
│   │   └── state_manager.py       # TopicStateManager — debounce + "shown once"
│   └── static/
│       └── index.html             # frontend: mic, board, scrapbook
├── data/
│   └── off_topic_examples.json   # curated "not syllabus content" phrases
├── chroma_db/                     # persisted vector collections
├── .env.example
├── requirements.txt
└── README.md
```

---

## Configuration

| Variable | Required | Description |
|---|---|---|
| `GEMINI_API_KEY` | Yes | Used for both prep-time trigger-phrase generation and (optionally) live STT |
| `CONFIRM_COUNT` | No (default `2`) | Consecutive confident matches needed before the board switches topics |
| `HARD_THRESHOLD` | No (default `0.35`) | Max vector distance to count as a confident topic match |
| `MARGIN_DELTA` | No (default `0.08`) | Minimum gap required between the top-2 topic matches to avoid an ambiguous call |

---

## How matching works

Each speech chunk passes through three gates before it's allowed to update the board:

```python
def classify_chunk(chunk_vector, hard_threshold=0.35, margin_delta=0.08):
    off_dist = off_topic_collection.query(chunk_vector, n_results=1)
    best_topic, best_dist = topic_collection.query(chunk_vector, n_results=2)[0]
    second_topic, second_dist = topic_collection.query(chunk_vector, n_results=2)[1]

    if off_dist < best_dist:                        # closer to "casual talk"
        return None
    if best_dist > hard_threshold:                   # not confident enough
        return None
    if (second_dist - best_dist) < margin_delta:      # ambiguous between two topics
        return None

    return best_topic
```

A gate-passing result then goes through `TopicStateManager`, which requires `CONFIRM_COUNT` consecutive matches for a *new* topic before switching the board — and never re-shows a topic already shown once in the same lecture.

---

## Known limitations

- Off-topic detection is only as good as the curated `off_topic_examples.json` — ideally built from real lecture transcripts, not generic guesses
- A revisited topic (teacher returns to it later in the lecture) won't re-display by default
- Single active lecture stream per backend instance — not load-tested for concurrent classrooms
- Hindi/Hinglish trigger-phrase coverage depends on prep-time prompt quality and needs periodic review

---

## Roadmap

- [ ] Switch embedding model to BGE-M3 across all collections
- [ ] Separate trigger-phrase vectors (one per phrase, not combined)
- [ ] Add off-topic collection + gating
- [ ] Add 2-level (coarse → fine) topic routing
- [ ] Add topic state machine (debounce + shown-once)
- [ ] WebSocket push from backend to frontend (replace polling)
- [ ] Multi-classroom / concurrent session support
- [ ] Configurable "allow topic revisit" behavior

---

## Contributing

Issues and PRs welcome. If you're tuning `HARD_THRESHOLD` / `MARGIN_DELTA` / `CONFIRM_COUNT` against real classroom recordings, please share your findings — these values will likely need adjustment per subject and per teacher's speaking style.

---

## License

Add your chosen license here (e.g. MIT) before publishing.
