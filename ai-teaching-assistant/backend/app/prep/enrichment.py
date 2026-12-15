"""
app/prep/enrichment.py
───────────────────────
Stage 3a: Topic Enrichment using Gemini 2.5 Flash.

For each topic in a chapter, Gemini generates:
  1. aliases[]       — Hindi, English, Hinglish names teachers use in class
                       e.g. ["Partition of Bengal", "Bang-Bhang", "Bengal Vibhajan"]
  2. sample_lines[]  — 6-8 spoken classroom sentences a teacher would say
                       e.g. ["Ab hum baat karte hain 1905 ke Bengal Partition ki..."]
  3. visual_type     — primary visual needed: map/portrait/timeline/diagram/photo
  4. search_queries[]— 4-5 image search queries from different angles
                       e.g. ["Bengal partition 1905 map", "Lord Curzon portrait historical"]

All output saved to:
  topic_aliases table  — for alias matching in live class
  topic_lines table    — sample lines (embedded later by embedder_v2)
  topics.visual_type   — updated in topics table

Also adds visual_type + search_queries to a JSON column for visual_builder to use.

Usage:
  from app.prep.enrichment import run_enrichment
  await run_enrichment(subject="History", chapter_name="Gandhian Era First Phase")
"""

from __future__ import annotations

import os
import re
import json
import asyncio
from typing import Optional

from dotenv import load_dotenv
load_dotenv()

from app.llm_client import gemini_model
from app.db.postgres import get_pool, save_topic_aliases, save_topic_lines

# ── Gemini prompts ────────────────────────────────────────────────────────────

_ENRICHMENT_SYSTEM = """You are an expert educator assistant for Indian government exam preparation (UPSC/SSC/State PSC).
You understand how teachers teach in Hindi, English, and Hinglish (mixed Hindi-English).
You will receive a topic name and its chapter context, and must return structured JSON output."""

_ENRICHMENT_USER_TEMPLATE = """Topic: "{topic_text}"
Chapter: "{chapter_name}"
Subject: "{subject_name}"

Generate the following for this topic. Return ONLY valid JSON, no explanation:

{{
  "aliases": [
    // 6-10 names/terms teachers use for this topic in class
    // Include: English name, Hindi name, common Hinglish versions, abbreviations
    // ALWAYS include Devanagari spellings too: the Hindi name AND the English name written
    // in Devanagari as a speech-to-text model would write it (e.g. "मेसोलिथिक", "बंगाल विभाजन")
    // Example for "Partition of Bengal": ["Partition of Bengal", "Bengal Vibhajan", "Bang-Bhang", "1905 ka vibhajan"]
  ],
  "sample_lines": [
    // 6-8 complete sentences a teacher would say while teaching THIS topic
    // Mix of Hindi, English, and Hinglish — as teachers actually speak in class
    // Each line should be 10-25 words, covering different aspects of the topic
    // Example: "Ab hum 1905 ki baat karte hain jab Lord Curzon ne Bengal ko do hisson mein baant diya"
  ],
  "visual_type": "map|portrait|timeline|diagram|photo",
  // Choose ONE primary visual type:
  // - map: geographic locations, battles, routes, partitions, boundaries
  // - portrait: important persons, leaders, freedom fighters
  // - timeline: sequence of events, chronology, evolution
  // - diagram: processes, flowcharts, comparisons, structures
  // - photo: historical events, movements, buildings, monuments
  "search_queries": [
    // 4-5 image search queries to find the best visuals for this topic
    // Be specific: include year, person name, place name
    // Vary the angle: map + person + event + artifact
    // Example: ["Bengal partition 1905 historical map", "Lord Curzon Viceroy portrait", "Swadeshi movement protest photo 1905", "Bengal partition protest poster historical"]
  ]
}}"""


def _call_gemini_enrichment(
    topic_text: str,
    chapter_name: str,
    subject_name: str,
) -> dict:
    """
    Call Gemini to enrich one topic. Returns parsed JSON dict.
    Retries once on parse failure with a stricter prompt.
    """
    prompt = _ENRICHMENT_USER_TEMPLATE.format(
        topic_text=topic_text,
        chapter_name=chapter_name,
        subject_name=subject_name,
    )
    full_prompt = f"{_ENRICHMENT_SYSTEM}\n\n{prompt}"

    for attempt in range(2):
        try:
            resp = gemini_model.generate_content(full_prompt)
            raw  = (resp.text or "").strip()

            # Strip markdown code fences if present
            raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.MULTILINE)
            raw = re.sub(r"\s*```$",          "", raw, flags=re.MULTILINE)

            # Remove JS-style comments before parsing
            raw = re.sub(r"//[^\n]*", "", raw)
            raw = raw.strip()

            data = json.loads(raw)

            # Validate required keys
            if not all(k in data for k in ("aliases", "sample_lines", "visual_type", "search_queries")):
                raise ValueError("Missing required keys in Gemini response")

            # Normalise visual_type
            vt = str(data.get("visual_type", "photo")).lower().strip()
            valid_types = {"map", "portrait", "timeline", "diagram", "photo"}
            if vt not in valid_types:
                # Try to extract from string like "map|portrait"
                for vv in valid_types:
                    if vv in vt:
                        vt = vv
                        break
                else:
                    vt = "photo"
            data["visual_type"] = vt

            # Ensure lists
            data["aliases"]        = [str(a).strip() for a in data.get("aliases", []) if str(a).strip()]
            data["sample_lines"]   = [str(l).strip() for l in data.get("sample_lines", []) if str(l).strip()]
            data["search_queries"] = [str(q).strip() for q in data.get("search_queries", []) if str(q).strip()]

            return data

        except (json.JSONDecodeError, ValueError) as e:
            if attempt == 0:
                print(f"    [enrichment] JSON parse failed (attempt 1), retrying: {e}")
                continue
            print(f"    [enrichment] JSON parse failed (attempt 2): {e}")
            print(f"    [enrichment] Raw response: {raw[:200]}")
            # Return safe defaults
            return {
                "aliases":        [topic_text],
                "sample_lines":   [f"Ab hum {topic_text} ke baare mein padhenge"],
                "visual_type":    "photo",
                "search_queries": [f"{topic_text} historical India"],
            }

    return {}


# ── Save enrichment to DB ─────────────────────────────────────────────────────

async def _save_enrichment(
    topic_id: str,
    topic_text: str,
    enrichment: dict,
) -> None:
    """Save aliases, sample_lines, visual_type, search_queries to DB."""
    pool = get_pool()

    # 1. Save aliases
    aliases = []
    for alias in enrichment.get("aliases", []):
        # Detect language heuristically
        lang = _detect_language(alias)
        aliases.append({"text": alias, "language": lang})

    # Always include the original topic text as English alias
    if not any(a["text"].lower() == topic_text.lower() for a in aliases):
        aliases.insert(0, {"text": topic_text, "language": "en"})

    await save_topic_aliases(topic_id, aliases)

    # 2. Save sample lines (without embeddings — embedder_v2 adds those later)
    lines = [{"text": line, "embedding": None} for line in enrichment.get("sample_lines", [])]
    await save_topic_lines(topic_id, lines)

    # 3. Update topics table: visual_type + search_queries JSON
    visual_type    = enrichment.get("visual_type", "photo")
    search_queries = enrichment.get("search_queries", [])

    async with pool.acquire() as conn:
        await conn.execute(
            """
            UPDATE topics
            SET visual_type    = $1,
                search_queries = $2::jsonb
            WHERE id = $3::uuid
            """,
            visual_type,
            json.dumps(search_queries),
            topic_id,
        )


def _detect_language(text: str) -> str:
    """
    Heuristic language detection for alias tagging.
    - Contains Devanagari → 'hi'
    - Mostly ASCII with common Hindi words → 'hinglish'
    - Otherwise → 'en'
    """
    # Check for Devanagari characters
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"

    # Common Hinglish indicators
    hinglish_words = {
        "ka", "ki", "ke", "ko", "se", "mein", "par", "aur", "hai", "tha",
        "ne", "ho", "jo", "bhi", "kya", "wala", "wali", "wale", "ka",
        "hain", "the", "thi", "tak", "ab", "phir", "lekin",
    }
    words = set(text.lower().split())
    if words & hinglish_words:
        return "hinglish"

    return "en"


# ── Schema migration: add visual_type + search_queries columns if missing ──────

async def _ensure_topic_columns() -> None:
    """Add visual_type and search_queries columns to topics if not present."""
    pool = get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            ALTER TABLE topics
                ADD COLUMN IF NOT EXISTS visual_type    TEXT,
                ADD COLUMN IF NOT EXISTS search_queries JSONB
            """
        )


# ── Main enrichment function ──────────────────────────────────────────────────

async def run_enrichment(
    subject: str,
    chapter_name: str,
    overwrite: bool = False,
) -> dict:
    """
    Run Gemini enrichment for all topics in a chapter.

    Parameters
    ----------
    subject      : e.g. "History"
    chapter_name : e.g. "Gandhian Era First Phase"
    overwrite    : If False, skip topics that already have aliases.
                   If True, regenerate everything.

    Returns
    -------
    Summary dict with counts.
    """
    print("=" * 60)
    print(f"[enrichment] {subject} / {chapter_name}")
    print("=" * 60)

    # Ensure columns exist
    await _ensure_topic_columns()

    pool = get_pool()

    # Get chapter
    async with pool.acquire() as conn:
        chapter = await conn.fetchrow(
            """
            SELECT c.id, c.name, s.name AS subject_name
            FROM chapters c
            JOIN subjects s ON s.id = c.subject_id
            WHERE s.name = $1 AND c.name = $2
            """,
            subject, chapter_name,
        )

    if not chapter:
        raise ValueError(f"Chapter '{chapter_name}' not found for '{subject}'. Run sheet_sync first.")

    chapter_id   = str(chapter["id"])
    subject_name = chapter["subject_name"]

    # Get all topics for chapter
    async with pool.acquire() as conn:
        topics = await conn.fetch(
            """
            SELECT t.id, t.topic_text, t.order_index,
                   COUNT(ta.id) AS alias_count
            FROM topics t
            LEFT JOIN topic_aliases ta ON ta.topic_id = t.id
            WHERE t.chapter_id = $1::uuid
            GROUP BY t.id
            ORDER BY t.order_index
            """,
            chapter_id,
        )

    if not topics:
        raise ValueError(f"No topics found for '{chapter_name}'. Run sheet_sync first.")

    stats = {"total": len(topics), "enriched": 0, "skipped": 0, "failed": 0}

    for i, topic in enumerate(topics, 1):
        topic_id   = str(topic["id"])
        topic_text = topic["topic_text"]
        has_data   = topic["alias_count"] > 0

        if has_data and not overwrite:
            print(f"  [{i}/{len(topics)}] SKIP '{topic_text[:50]}' (already enriched)")
            stats["skipped"] += 1
            continue

        print(f"  [{i}/{len(topics)}] Enriching: '{topic_text[:60]}'")

        try:
            enrichment = _call_gemini_enrichment(topic_text, chapter_name, subject_name)
            await _save_enrichment(topic_id, topic_text, enrichment)

            print(
                f"    ✓ {len(enrichment['aliases'])} aliases, "
                f"{len(enrichment['sample_lines'])} lines, "
                f"type={enrichment['visual_type']}, "
                f"{len(enrichment['search_queries'])} queries"
            )
            stats["enriched"] += 1

        except Exception as e:
            print(f"    ✗ Failed: {e}")
            stats["failed"] += 1

        # Small delay to avoid Gemini rate limits
        if i < len(topics):
            await asyncio.sleep(0.5)

    print(f"\n[enrichment] ✓ Done!")
    print(f"  Total   : {stats['total']}")
    print(f"  Enriched: {stats['enriched']}")
    print(f"  Skipped : {stats['skipped']}")
    print(f"  Failed  : {stats['failed']}")

    return stats


async def get_enrichment_summary(subject: str, chapter_name: str) -> list[dict]:
    """
    Return enrichment status for all topics in a chapter.
    Useful for checking what's been done.
    """
    pool = get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT
                t.topic_text,
                t.order_index,
                t.visual_type,
                t.search_queries,
                COUNT(DISTINCT ta.id) AS alias_count,
                COUNT(DISTINCT tl.id) AS line_count
            FROM topics t
            JOIN chapters c   ON c.id = t.chapter_id
            JOIN subjects s   ON s.id = c.subject_id
            LEFT JOIN topic_aliases ta ON ta.topic_id = t.id
            LEFT JOIN topic_lines   tl ON tl.topic_id = t.id
            WHERE s.name = $1 AND c.name = $2
            GROUP BY t.id, t.topic_text, t.order_index, t.visual_type, t.search_queries
            ORDER BY t.order_index
            """,
            subject, chapter_name,
        )
    return [dict(r) for r in rows]
