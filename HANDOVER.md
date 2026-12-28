# Handover — Visual Scrapbook (Live Lecture Board)

Written 21 December 2026. Read this first when picking the project up in a new session.

## What this is

A smart-board app for classroom teaching. The teacher picks a subject and chapter, starts the class
and teaches. The board listens and shows visuals for whatever is being taught: maps, timelines,
comparison tables, flows, key facts and pictures. The goal is the feel of an explainer video that
follows the narration, with very low delay.

- Repo: https://github.com/khushiYadav-01/Content_Revamp_ (public)
- App folder: `ai-teaching-assistant/` (`backend/` FastAPI, `frontend/` React + Vite + Tailwind)
- Full setup and pipeline steps: `ai-teaching-assistant/README.md`

## Where things stand

`main` and `storyboard-streaming-asr` point to the same commit on GitHub. Nothing is unpushed.

| Area | State |
|---|---|
| Storyboards (per-topic ordered "beats") | Built. Tested with unit tests and a sample chapter. **Not run against real Gemini or the real database.** |
| Board follows the teacher (topic, beat, piece-by-piece reveal) | Built. 37 backend tests pass. Checked in the browser with typed sentences. **Not checked with a real microphone.** |
| Streaming speech-to-text (Google STT v2) | Code written, tested with a fake provider only. **Never run against the real Google API.** |
| New dark UI | Built. Checked in the browser at `/demo` and with the demo backend. |
| Demo backend (no database, no Google account) | Works. This is the only way the app has been run end to end so far. |
| Real backend | **Cannot run yet** — see "Blockers". |

## Run it (demo mode, works on any machine)

```powershell
cd ai-teaching-assistant/backend
pip install -r requirements.txt
python scripts/demo_server.py
```

```powershell
cd ai-teaching-assistant/frontend
npm install
npm run dev:demo
```

Open `http://localhost:5173/?debug=1`, press **Start class**, and type what the teacher would say in
the box at the top. Sentences that exercise everything:

1. `harappa ravi nadi par hai aur phir kalibangan` — Major sites map opens, two pins drop
2. `gujarat mein dholavira bhi mila` — camera flies to Gujarat
3. `harappa ki khoj 1921 mein hui aur 1922 mein mohenjodaro` — timeline
4. `mohenjodaro ka great bath bahut famous hai` — comparison table
5. `in shehron mein drainage aur grid wali streets thi` — switches to Town planning by itself

Notes:

- The demo backend listens on **8010** (port 8000 was taken by another program on the dev machine).
  `npm run dev:demo` proxies to 8010; plain `npm run dev` proxies to the real backend on 8000.
- `?debug=1` adds the typed-transcript box. Without it the app only listens to the mic.
- The mic does nothing in demo mode (no speech-to-text there).
- `http://localhost:5173/demo` shows a hand-written storyboard with no backend at all.

## Full sample chapter: The Revolt of 1857

`backend/scripts/demo_chapters/revolt_of_1857.json` is a complete hand-written chapter. Its subject,
chapter name and topics come from the official Topic List Sheet (History, UNIT 3, "The Revolt of
1857"): **Major Causes, Leaders and Centers, Why It Failed, Consequences**. It has 17 visuals (maps,
timelines, tables, flows, key facts), with reveal words in Roman Hindi, Devanagari and English for
every element. Add another chapter by dropping a JSON file of the same shape in that folder; the
demo backend lists it automatically.

In demo mode the **mic works** through the browser's own speech recognition (Chrome or Edge, Hindi):
press Start class, then Start mic, and teach. The browser sends the audio to its vendor's speech
service. This path has been tested with typed text and unit tests, **not with a real voice**.

How well it follows, measured on two 60-sentence lectures written independently of the chapter
(fed word by word, as speech-to-text would deliver them):

| Lecture | Right topic on screen (Roman) | (Devanagari) |
|---|---|---|
| First (used to find and fix problems) | 56/60 | 56/60 |
| Second (never used for tuning; different order and style) | 50/60 | 54/60 |

The board usually arrives one sentence after the teacher moves to a new topic. Most remaining
misses are connective talk with no facts, and the teacher briefly recalling an earlier topic.

Lessons for writing chapters: do not use chapter-wide words ("sipahi", "rifle") as reveal words, and
when a name matters in two topics list it in both, otherwise it pulls the board to the wrong one.

## Checks

```powershell
cd ai-teaching-assistant/backend
python -m pytest tests -q
```

```powershell
cd ai-teaching-assistant/frontend
npx eslint src
npx vite build
```

Last run: 55 tests passed, lint clean, build succeeded (only the usual chunk-size warning).

## How the live side works

```
mic → browser AudioWorklet (16-bit PCM, 100 ms frames) → WebSocket (binary)
    → Google STT streaming → interim transcripts
    → Follower (topic / beat / reveal) → WebSocket JSON → board
```

If streaming STT is not configured or fails, the board falls back to uploading 7-second chunks
(transcribed by Gemini).

| File | What it does |
|---|---|
| `backend/app/main.py` | REST API and the class WebSocket `/ws/live/{session_id}`. The protocol is documented in the `live_classroom` docstring. |
| `backend/app/live/follow.py` | `Follower`: decides topic switch, beat change and element reveal from each transcript. Pure Python, no model or DB. |
| `backend/app/live/beats.py` | Beat triggers, per-element reveal keys (`parts`), `ensure_parts`, `resolve_storyboard`. |
| `backend/app/live/matcher_v2.py` | `ChapterState`, announcement patterns ("ab hum X padhenge", Devanagari too), chapter loading. |
| `backend/app/live/asr_streaming.py` | Google STT v2 streaming transcriber; returns `None` when not configured. |
| `backend/app/prep/storyboard.py` | Storyboard generation with Gemini, validation (`normalize_storyboard`), fallback. |
| `backend/scripts/build_storyboard.py` | CLI: `python -m scripts.build_storyboard --subject … --chapter … [--overwrite] [--status]` |
| `backend/scripts/demo_server.py`, `demo_chapter.json` | Demo backend and its sample chapter. |
| `frontend/src/hooks/useWebSocket.js` | Class socket: topic, beat, revealed elements, live caption, ASR mode. |
| `frontend/src/hooks/useAudioStreamer.js`, `public/pcm-worklet.js` | Mic capture for streaming. |
| `frontend/src/components/StoryboardStage.jsx`, `MapBeat.jsx` | The board: beat renderers, reveal animation, map fly-to. |
| `frontend/src/App.jsx` | Shell, header, topic rail, welcome screen. |

Key rules of the follower:

- An announcement switches topic at once. Without one, the topic changes when its name, or two
  words that belong only to that topic, are heard within 15 seconds (`SWITCH_SCORE`,
  `EVIDENCE_WINDOW_SECONDS` in `follow.py`).
- The board moves to the beat that most of the spoken words belong to.
- Each beat has `parts`: for every element, the words that reveal it. Elements with no words are
  visible from the start. Picking a beat by hand shows all of it.
- Embedding-based matching exists but is off (`EMBEDDING_FALLBACK_ENABLED = False` in
  `matcher_v2.py`). Matching is on words, not meaning.

## Blockers for the real backend

1. **Database.** The Supabase connection string that was in use no longer resolves ("tenant/user
   not found"). A working `POSTGRES_URL` is needed in `backend/.env`. Note the app loads
   `backend/.env`, not `.env.local`.
2. **Google credentials.** `backend/credentials/` has no service-account key. Needed for Gemini
   (Vertex AI) and for Speech-to-Text. The Cloud Speech-to-Text API must be enabled on the project.
3. **Embeddings.** The `.npy` files are not in git (ignored by design). Regenerate with
   `python -m scripts.embed_chapter` once the database works.
4. **Python packages.** Run `pip install -r requirements.txt`; `sentence_transformers`, `torch` and
   `google-genai` were not installed on the dev machine.

`backend/.env.example` lists every variable, including `ASR_PROVIDER`, `ASR_STREAM_LOCATION`,
`ASR_STREAM_MODEL` and `ASR_STREAM_LANGUAGES`.

## What to do next, in order

1. Get the real backend running (the four blockers above).
2. Run `python -m scripts.enrichment --overwrite` so topics get Devanagari aliases, then
   `python -m scripts.build_storyboard --subject … --chapter … --overwrite`. Read the generated
   storyboards: the prompt for `parts` has never been run against real Gemini.
3. Test streaming STT with a real mic. Open question: whether the `long` model returns interim
   results for `hi-IN`. If not, try `chirp_3` in the `us` or `eu` location.
4. Measure real delay from speech to visual.
5. Then the ideas not built yet:
   - Matching on meaning (embeddings at beat level), so the teacher need not use the exact words.
   - Syllabus-only pipeline: subject and topic list in, storyboards out, without a PPT.
   - Live generation of a card for something not in the storyboard. Risky for exam content
     (unreviewed facts on the board); suggested only as a "add this to the storyboard" suggestion.

## Known limits

- A storyboard element is revealed only when one of its words (or its Hindi spelling) is spoken.
- In the demo chapter, key facts appear all at once because they have no reveal words.
- Storyboards saved before `parts` existed reveal only by place name, year and first table cell
  until rebuilt with `--overwrite`.
- The old white topic card (topics without a storyboard) has not been checked on the dark theme
  with real data.

## Working rules for this repo

- **Commits show only the repository owner as author.** Do not add co-author trailers or
  "generated with" lines to commits or pull requests.
- **Never commit secrets.** `.env`, `.env.*` (except `.env.example`) and `credentials/*.json` are
  ignored. Env files were once committed by mistake; the history was rewritten and the old repo
  deleted. Rotating those old keys (database, Tavily, Unsplash, Mapbox) is still recommended.
- The repo is public. Consider making it private.
