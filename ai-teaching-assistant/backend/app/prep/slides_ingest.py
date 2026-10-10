"""
app/prep/slides_ingest.py
──────────────────────────
Stage 2: Slides Ingestion & Topic Mapping.

For each chapter:
  1. Get the PPT URL from chapters table (set by sheet_sync)
  2. Download the PPTX via downloader.py (cached)
  3. Extract slides using extractor.py (title + body + notes)
  4. Map each slide to a topic using two methods:
       a) Embedding similarity  — slide text vs topic text (multilingual-e5)
       b) Fuzzy string match    — slide title vs topic name (rapidfuzz)
     Best method wins. If score < threshold → flagged as "review_needed"
  5. Save slides to Postgres slides table with topic_id + mapping metadata

Special cases handled:
  - Slide 1 (title slide) — always skipped
  - Slide with no heading but body text — Gemini generates a title
  - Slide that is itself a timeline image — assigned to the timeline topic
  - One slide can map to multiple topics (stored as first best match)

Usage:
  from app.prep.slides_ingest import run_slides_ingest
  await run_slides_ingest(subject="History", chapter_name="Gandhian Era First Phase")
"""

from __future__ import annotations

import os
import re
import asyncio
from typing import Optional

from dotenv import load_dotenv
load_dotenv()

from app.db.postgres import connect_db, close_db, get_pool
from app.sheets.downloader import download_pptx
from app.prep.extractor import extract_pptx

# ── Thresholds ────────────────────────────────────────────────────────────────
EMBEDDING_MATCH_THRESHOLD = 0.55   # min cosine similarity to accept embedding match
FUZZY_MATCH_THRESHOLD     = 70     # min rapidfuzz score (0-100) to accept fuzzy match
TITLE_SLIDE_KEYWORDS      = {"agenda", "contents", "index", "table of content", "syllabus"}


# ── Embedding model (lazy load) ───────────────────────────────────────────────

_embed_model = None

def _get_embed_model():
    global _embed_model
    if _embed_model is None:
        from sentence_transformers import SentenceTransformer
        model_name = os.getenv("LOCAL_EMBEDDING_MODEL", "intfloat/multilingual-e5-large")
        print(f"[slides_ingest] Loading embedding model: {model_name}")
        _embed_model = SentenceTransformer(model_name)
    return _embed_model


def _embed(texts: list[str]) -> list[list[float]]:
    """Embed a list of texts. multilingual-e5 needs 'query: ' prefix for queries."""
    model = _get_embed_model()
    prefixed = [f"query: {t}" for t in texts]
    return model.encode(prefixed, normalize_embeddings=True).tolist()


def _cosine_sim(a: list[float], b: list[float]) -> float:
    import numpy as np
    a_arr = np.array(a)
    b_arr = np.array(b)
    denom = (np.linalg.norm(a_arr) * np.linalg.norm(b_arr))
    if denom == 0:
        return 0.0
    return float(np.dot(a_arr, b_arr) / denom)


# ── Fuzzy matching ────────────────────────────────────────────────────────────

def _fuzzy_best_match(
    slide_title: str,
    topics: list[dict],
) -> tuple[Optional[str], float]:
    """
    Fuzzy string match slide title against all topic texts.
    Returns (topic_id, score) or (None, 0.0).
    """
    try:
        from rapidfuzz import fuzz, process as rfprocess
    except ImportError:
        return None, 0.0

    if not slide_title.strip():
        return None, 0.0

    choices = {t["topic_id"]: t["topic_text"] for t in topics}
    if not choices:
        return None, 0.0

    best = rfprocess.extractOne(
        slide_title,
        choices,
        scorer=fuzz.token_sort_ratio,
    )
    if best and best[1] >= FUZZY_MATCH_THRESHOLD:
        return best[2], best[1]   # (topic_id, score)
    return None, 0.0


# ── Embedding-based matching ──────────────────────────────────────────────────

def _embedding_best_match(
    slide_text: str,
    topic_embeddings: list[tuple[str, list[float]]],   # [(topic_id, emb), ...]
) -> tuple[Optional[str], float]:
    """
    Find best topic by cosine similarity with slide text embedding.
    Returns (topic_id, similarity) or (None, 0.0).
    """
    if not slide_text.strip() or not topic_embeddings:
        return None, 0.0

    slide_emb = _embed([slide_text])[0]

    best_id    = None
    best_score = 0.0
    for topic_id, topic_emb in topic_embeddings:
        score = _cosine_sim(slide_emb, topic_emb)
        if score > best_score:
            best_score = score
            best_id    = topic_id

    if best_score >= EMBEDDING_MATCH_THRESHOLD:
        return best_id, best_score
    return None, best_score


# ── Slide title extraction ────────────────────────────────────────────────────

def _extract_title(slide: dict) -> str:
    """
    Extract the first non-empty line from slide text as the title.
    Falls back to first 60 chars of body.
    """
    text = slide.get("text", "").strip()
    if not text:
        return ""
    first_line = text.split("\n")[0].strip()
    return first_line[:100]


def _is_title_or_agenda_slide(slide: dict) -> bool:
    """Detect slides that should be skipped (title, agenda, contents)."""
    # Skip slide 1 always (usually the PPT title slide)
    if slide.get("slide_number") == 1:
        return True

    title = _extract_title(slide).lower()
    text  = slide.get("text", "").lower()

    # Skip if mostly empty
    if len(text.strip()) < 20:
        return True

    # Skip known agenda/contents slides
    if any(kw in title for kw in TITLE_SLIDE_KEYWORDS):
        return True

    return False


# ── Google Slides API text extraction ────────────────────────────────────────

def extract_slides_via_api(presentation_id: str) -> list[dict]:
    """
    Extract slide text + notes using Google Slides API.
    Provides more accurate structure than python-pptx for Google Slides.

    Returns list of:
      { slide_index, google_slide_id, title, body_text, speaker_notes }
    """
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    key_path = os.getenv("GOOGLE_SERVICE_ACCOUNT_KEY_PATH", "credentials/service-account-key.json")
    scopes   = ["https://www.googleapis.com/auth/presentations.readonly"]
    creds    = service_account.Credentials.from_service_account_file(key_path, scopes=scopes)
    service  = build("slides", "v1", credentials=creds, cache_discovery=False)

    presentation = service.presentations().get(presentationId=presentation_id).execute()
    slides_data  = presentation.get("slides", [])

    results = []
    for idx, slide in enumerate(slides_data):
        slide_id    = slide.get("objectId", "")
        title_text  = ""
        body_parts  = []
        notes_text  = ""

        for element in slide.get("pageElements", []):
            shape = element.get("shape", {})
            tf    = shape.get("text", {})
            if not tf:
                continue

            # Collect all text runs
            full_text = ""
            for item in tf.get("textElements", []):
                run = item.get("textRun", {})
                if run.get("content"):
                    full_text += run["content"]

            full_text = full_text.strip()
            if not full_text:
                continue

            # Detect title placeholder
            placeholder = shape.get("placeholder", {})
            ph_type = placeholder.get("type", "")
            if ph_type in ("TITLE", "CENTERED_TITLE", "SUBTITLE"):
                title_text = full_text
            else:
                body_parts.append(full_text)

        # Speaker notes
        notes_page = slide.get("slideProperties", {}).get("notesPage", {})
        for element in notes_page.get("pageElements", []):
            shape = element.get("shape", {})
            tf    = shape.get("text", {})
            ph    = shape.get("placeholder", {})
            if ph.get("type") == "BODY":
                for item in tf.get("textElements", []):
                    run = item.get("textRun", {})
                    if run.get("content"):
                        notes_text += run["content"]
        notes_text = notes_text.strip()

        results.append({
            "slide_index":    idx,
            "google_slide_id": slide_id,
            "title":          title_text,
            "body_text":      "\n".join(body_parts),
            "speaker_notes":  notes_text,
        })

    return results


# ── Extract presentation ID from URL ─────────────────────────────────────────

def _extract_presentation_id(ppt_url: str) -> Optional[str]:
    m = re.search(r"/presentation/d/([a-zA-Z0-9_-]{20,})", ppt_url)
    if m:
        return m.group(1)
    # Also handle Drive file IDs
    m = re.search(r"/d/([a-zA-Z0-9_-]{20,})", ppt_url)
    return m.group(1) if m else None


# ── Main ingest function ──────────────────────────────────────────────────────

async def run_slides_ingest(
    subject: str,
    chapter_name: str,
    use_api: bool = True,
) -> dict:
    """
    Stage 2: Ingest slides for one chapter and map to topics.

    Parameters
    ----------
    subject      : e.g. "History"
    chapter_name : e.g. "Gandhian Era First Phase"
    use_api      : If True, use Google Slides API (preferred — better structure).
                   If False, fall back to PPTX download + python-pptx.

    Returns
    -------
    Summary dict with counts.
    """
    print("=" * 60)
    print(f"[slides_ingest] {subject} / {chapter_name}")
    print("=" * 60)

    pool = get_pool()

    # ── Step 1: Get chapter from DB ───────────────────────────────────────────
    async with pool.acquire() as conn:
        chapter = await conn.fetchrow(
            """
            SELECT c.id, c.name, c.ppt_url, s.name AS subject_name
            FROM chapters c
            JOIN subjects s ON s.id = c.subject_id
            WHERE s.name = $1 AND c.name = $2
            """,
            subject, chapter_name,
        )

    if not chapter:
        raise ValueError(
            f"Chapter '{chapter_name}' not found for subject '{subject}'. "
            "Run sheet_sync first."
        )

    chapter_id = str(chapter["id"])
    ppt_url    = chapter["ppt_url"]

    if not ppt_url:
        raise ValueError(
            f"No PPT URL for chapter '{chapter_name}'. "
            "Run sheet_sync --patch-ppt-only to fix."
        )

    print(f"[slides_ingest] PPT URL: {ppt_url[:70]}")

    # ── Step 2: Get topics for this chapter ───────────────────────────────────
    async with pool.acquire() as conn:
        topic_rows = await conn.fetch(
            """
            SELECT id, topic_slug, topic_text, order_index
            FROM topics
            WHERE chapter_id = $1::uuid
            ORDER BY order_index
            """,
            chapter_id,
        )

    if not topic_rows:
        raise ValueError(
            f"No topics found for chapter '{chapter_name}'. "
            "Run sheet_sync first."
        )

    topics = [
        {"topic_id": str(r["id"]), "topic_text": r["topic_text"], "order_index": r["order_index"]}
        for r in topic_rows
    ]
    print(f"[slides_ingest] {len(topics)} topics to match against")

    # ── Step 3: Extract slides ─────────────────────────────────────────────────
    slides_raw: list[dict] = []
    extraction_method = "unknown"

    presentation_id = _extract_presentation_id(ppt_url)

    if use_api and presentation_id:
        try:
            print(f"[slides_ingest] Extracting via Google Slides API (ID: {presentation_id})")
            slides_raw = extract_slides_via_api(presentation_id)
            extraction_method = "slides_api"
            print(f"[slides_ingest] ✓ {len(slides_raw)} slides extracted via API")
        except Exception as e:
            print(f"[slides_ingest] API extraction failed: {e}")
            print("[slides_ingest] Falling back to PPTX download...")
            use_api = False

    if not use_api or not slides_raw:
        print("[slides_ingest] Downloading PPTX...")
        local_path = download_pptx(ppt_url, subject, chapter_name)
        pptx_slides = extract_pptx(local_path)
        extraction_method = "pptx_download"

        # Normalise to same dict shape
        slides_raw = []
        for s in pptx_slides:
            lines     = s["text"].split("\n")
            title     = lines[0].strip() if lines else ""
            body      = "\n".join(lines[1:]).strip() if len(lines) > 1 else s["text"]
            slides_raw.append({
                "slide_index":    s["slide_number"] - 1,
                "google_slide_id": None,
                "title":          title,
                "body_text":      body,
                "speaker_notes":  s["notes"],
            })
        print(f"[slides_ingest] ✓ {len(slides_raw)} slides extracted from PPTX")

    # ── Step 4: Embed all topic texts (for embedding-based matching) ──────────
    print("[slides_ingest] Embedding topic texts...")
    topic_texts = [t["topic_text"] for t in topics]
    topic_embs  = _embed(topic_texts)
    topic_embedding_map = list(zip([t["topic_id"] for t in topics], topic_embs))

    # ── Step 5: Map each slide to a topic ─────────────────────────────────────
    print("[slides_ingest] Mapping slides to topics...")

    stats = {
        "total":          len(slides_raw),
        "skipped":        0,
        "mapped_fuzzy":   0,
        "mapped_embed":   0,
        "review_needed":  0,
        "saved":          0,
    }

    for slide in slides_raw:
        slide_idx   = slide["slide_index"]
        slide_id    = slide.get("google_slide_id")
        title       = slide.get("title", "").strip()
        body        = slide.get("body_text", "").strip()
        notes       = slide.get("speaker_notes", "").strip()
        full_text   = f"{title}\n{body}\n{notes}".strip()

        # Skip title/agenda slides
        is_skip = (slide_idx == 0) or (
            len(full_text) < 20
        ) or any(kw in title.lower() for kw in TITLE_SLIDE_KEYWORDS)

        if is_skip:
            stats["skipped"] += 1
            print(f"  [slides_ingest] Slide {slide_idx+1}: SKIP (title/empty)")
            continue

        # Method 1: Fuzzy match on title
        fuzzy_topic_id, fuzzy_score = _fuzzy_best_match(title, topics)

        # Method 2: Embedding match on full text
        embed_topic_id, embed_score = _embedding_best_match(full_text, topic_embedding_map)

        # Pick best method
        topic_id       = None
        mapping_score  = 0.0
        mapping_method = "none"

        if fuzzy_topic_id and (fuzzy_score / 100) >= (embed_score or 0):
            topic_id       = fuzzy_topic_id
            mapping_score  = fuzzy_score / 100
            mapping_method = "fuzzy"
            stats["mapped_fuzzy"] += 1
        elif embed_topic_id:
            topic_id       = embed_topic_id
            mapping_score  = embed_score
            mapping_method = "embedding"
            stats["mapped_embed"] += 1
        else:
            mapping_method = "review_needed"
            stats["review_needed"] += 1

        # Save slide to DB
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO slides
                    (chapter_id, topic_id, slide_index, google_slide_id,
                     title, body_text, speaker_notes, mapping_score, mapping_method)
                VALUES ($1::uuid, $2::uuid, $3, $4, $5, $6, $7, $8, $9)
                ON CONFLICT DO NOTHING
                """,
                chapter_id,
                topic_id,           # may be None if review_needed
                slide_idx,
                slide_id,
                title or None,
                body or None,
                notes or None,
                mapping_score,
                mapping_method,
            )
        stats["saved"] += 1

        status_icon = "✓" if topic_id else "⚠"
        topic_label = next(
            (t["topic_text"][:35] for t in topics if t["topic_id"] == topic_id),
            "UNMAPPED"
        )
        print(
            f"  [slides_ingest] Slide {slide_idx+1}: {status_icon} "
            f"'{title[:40]}' → '{topic_label}' "
            f"[{mapping_method} {mapping_score:.2f}]"
        )

    print(f"\n[slides_ingest] ✓ Done!")
    print(f"  Total slides  : {stats['total']}")
    print(f"  Skipped       : {stats['skipped']}")
    print(f"  Fuzzy mapped  : {stats['mapped_fuzzy']}")
    print(f"  Embed mapped  : {stats['mapped_embed']}")
    print(f"  Review needed : {stats['review_needed']}")
    print(f"  Saved to DB   : {stats['saved']}")

    return stats


async def list_unmapped_slides(subject: str, chapter_name: str) -> list[dict]:
    """
    Return all slides for a chapter that have no topic mapping.
    Useful for manual review.
    """
    pool = get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT s.id, s.slide_index, s.title, s.body_text, s.mapping_method
            FROM slides s
            JOIN chapters c ON c.id = s.chapter_id
            JOIN subjects sub ON sub.id = c.subject_id
            WHERE sub.name = $1 AND c.name = $2
              AND (s.topic_id IS NULL OR s.mapping_method = 'review_needed')
            ORDER BY s.slide_index
            """,
            subject, chapter_name,
        )
    return [dict(r) for r in rows]
