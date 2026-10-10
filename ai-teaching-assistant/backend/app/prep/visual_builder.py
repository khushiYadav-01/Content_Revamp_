"""
app/prep/visual_builder.py
───────────────────────────
Stage 3c: Visual Pack Builder.

For each topic in a chapter:
  1. Read search_queries from topics table (set by enrichment)
  2. Fetch image candidates:
       a) SerpAPI Google Images (primary — 20-30 candidates per topic)
       b) Wikimedia Commons (fallback if SerpAPI returns < 5 results)
  3. Score each candidate with Gemini Vision (0-10):
       - Relevant to topic?
       - Clear image quality?
       - Minimal text overlay?
       - No watermark?
       - Historically/factually accurate?
  4. Keep top 6-8 candidates per topic (status = 'pending' for review)
  5. Save to assets table with source_url, source, score, license

Scoring bands:
  8-10 → high confidence, likely approve
  5-7  → review carefully
  < 5  → likely reject

Usage:
  from app.prep.visual_builder import run_visual_builder
  await run_visual_builder(subject="History", chapter_name="Gandhian Era First Phase")
"""

from __future__ import annotations

import os
import re
import json
import asyncio
import base64
import requests
from typing import Optional
from urllib.parse import urlencode

from dotenv import load_dotenv
load_dotenv()

from app.llm_client import gemini_model
from app.db.postgres import get_pool, save_asset

# ── Config ────────────────────────────────────────────────────────────────────
SERPAPI_KEY         = os.getenv("SERPAPI_KEY", "")
MAX_CANDIDATES      = 25      # per search query
TOP_K_PER_TOPIC     = 8       # max assets saved per topic
MIN_SCORE_TO_SAVE   = 4.0     # discard images scoring below this
SERPAPI_BASE_URL    = "https://serpapi.com/search"
WIKIMEDIA_API_URL   = "https://commons.wikimedia.org/w/api.php"
REQUEST_TIMEOUT     = 20      # seconds

# ── SerpAPI image search ──────────────────────────────────────────────────────

def _serpapi_search_images(query: str, num: int = 20) -> list[dict]:
    """
    Search Google Images via SerpAPI.
    Returns list of {url, title, source, thumbnail}.
    """
    if not SERPAPI_KEY:
        return []

    params = {
        "engine":    "google_images",
        "q":         query,
        "num":       num,
        "api_key":   SERPAPI_KEY,
        "safe":      "active",
        "hl":        "en",
        "gl":        "in",   # India context for better results
    }

    try:
        resp = requests.get(
            SERPAPI_BASE_URL,
            params=params,
            timeout=REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
        data = resp.json()

        results = []
        for img in data.get("images_results", []):
            url = img.get("original") or img.get("link", "")
            if not url or not url.startswith("http"):
                continue
            # Skip SVG and very small images
            if url.lower().endswith(".svg"):
                continue
            results.append({
                "url":       url,
                "title":     img.get("title", ""),
                "source":    "serpapi",
                "thumbnail": img.get("thumbnail", ""),
                "license":   None,   # SerpAPI doesn't return license info
            })
        return results

    except Exception as e:
        print(f"    [visual_builder] SerpAPI error for '{query[:40]}': {e}")
        return []


# ── Wikimedia Commons search ──────────────────────────────────────────────────

def _wikimedia_search_images(query: str, limit: int = 20) -> list[dict]:
    """
    Search Wikimedia Commons for open-license images.
    Returns list of {url, title, source, license}.
    """
    try:
        # Step 1: search for files
        params = {
            "action":      "query",
            "list":        "search",
            "srsearch":    f"{query} filetype:bitmap",
            "srnamespace": "6",   # File namespace
            "srlimit":     limit,
            "format":      "json",
        }
        resp = requests.get(WIKIMEDIA_API_URL, params=params, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        pages = resp.json().get("query", {}).get("search", [])

        if not pages:
            return []

        # Step 2: get image URLs for found files
        titles = "|".join(p["title"] for p in pages[:limit])
        info_params = {
            "action":    "query",
            "titles":    titles,
            "prop":      "imageinfo",
            "iiprop":    "url|extmetadata",
            "iiurlwidth": 800,
            "format":    "json",
        }
        info_resp = requests.get(WIKIMEDIA_API_URL, params=info_params, timeout=REQUEST_TIMEOUT)
        info_resp.raise_for_status()
        info_data = info_resp.json()

        results = []
        for page in info_data.get("query", {}).get("pages", {}).values():
            imageinfo = page.get("imageinfo", [{}])[0]
            url       = imageinfo.get("thumburl") or imageinfo.get("url", "")
            if not url:
                continue

            # Extract license
            extmeta  = imageinfo.get("extmetadata", {})
            license_ = extmeta.get("LicenseShortName", {}).get("value", "Unknown")

            # Skip non-open licenses
            open_licenses = {"cc", "public domain", "pd", "cc0", "gfdl"}
            if not any(ol in license_.lower() for ol in open_licenses):
                continue

            title = page.get("title", "").replace("File:", "").strip()
            results.append({
                "url":     url,
                "title":   title,
                "source":  "wikimedia",
                "license": license_,
                "thumbnail": url,
            })
        return results

    except Exception as e:
        print(f"    [visual_builder] Wikimedia error for '{query[:40]}': {e}")
        return []


# ── Gemini Vision scoring ─────────────────────────────────────────────────────

_VISION_SYSTEM = """You are an expert educational content curator for Indian government exam preparation (UPSC/SSC/State PSC).
You evaluate images for use in classroom visual aids."""

_VISION_PROMPT_TEMPLATE = """Topic: "{topic_text}"
Chapter: "{chapter_name}"
Subject: "{subject_name}"
Expected visual type: {visual_type}

Evaluate this image on a scale of 0-10 for use as a classroom visual aid for this topic.

Scoring criteria:
- Relevance to the specific topic (most important): 0-4 points
- Image clarity and quality: 0-2 points  
- Minimal distracting text overlay: 0-1 point
- No watermarks or logos: 0-1 point
- Historical/factual accuracy (for maps, portraits, events): 0-2 points

Return ONLY a JSON object:
{{
  "score": <0-10 integer>,
  "reason": "<one sentence explaining the score>",
  "relevant": <true/false>
}}"""


def _score_image_with_gemini(
    image_url: str,
    topic_text: str,
    chapter_name: str,
    subject_name: str,
    visual_type: str,
) -> dict:
    """
    Score an image using Gemini Vision.
    Returns {"score": float, "reason": str, "relevant": bool}.
    Falls back to score=5 on any error.
    """
    try:
        # Download image for inline sending
        resp = requests.get(image_url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()

        content_type = resp.headers.get("Content-Type", "image/jpeg")
        if "jpeg" in content_type or "jpg" in content_type:
            mime = "image/jpeg"
        elif "png" in content_type:
            mime = "image/png"
        elif "webp" in content_type:
            mime = "image/webp"
        elif "gif" in content_type:
            mime = "image/gif"
        else:
            mime = "image/jpeg"

        image_data = base64.standard_b64encode(resp.content).decode("utf-8")

        from google.genai import types as gtypes

        prompt_text = _VISION_PROMPT_TEMPLATE.format(
            topic_text=topic_text,
            chapter_name=chapter_name,
            subject_name=subject_name,
            visual_type=visual_type,
        )
        full_prompt = f"{_VISION_SYSTEM}\n\n{prompt_text}"

        contents = [
            gtypes.Part.from_bytes(
                data=base64.standard_b64decode(image_data),
                mime_type=mime,
            ),
            gtypes.Part.from_text(text=full_prompt),
        ]

        resp_gemini = gemini_model.generate_content(contents)
        raw = (resp_gemini.text or "").strip()

        # Strip markdown fences
        raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.MULTILINE)
        raw = re.sub(r"\s*```$", "", raw, flags=re.MULTILINE)
        raw = re.sub(r"//[^\n]*", "", raw)

        data = json.loads(raw.strip())
        return {
            "score":    float(data.get("score", 5)),
            "reason":   str(data.get("reason", "")),
            "relevant": bool(data.get("relevant", True)),
        }

    except requests.RequestException:
        return {"score": 0.0, "reason": "image_download_failed", "relevant": False}
    except (json.JSONDecodeError, KeyError):
        return {"score": 5.0, "reason": "parse_error_default_score", "relevant": True}
    except Exception as e:
        print(f"      [visual_builder] Vision score error: {e}")
        return {"score": 4.0, "reason": str(e)[:80], "relevant": True}


# ── Deduplication ─────────────────────────────────────────────────────────────

def _dedup_candidates(candidates: list[dict]) -> list[dict]:
    """Remove duplicate URLs, keep first occurrence."""
    seen = set()
    result = []
    for c in candidates:
        url = c.get("url", "")
        if url and url not in seen:
            seen.add(url)
            result.append(c)
    return result


# ── Main visual builder ───────────────────────────────────────────────────────

async def run_visual_builder(
    subject: str,
    chapter_name: str,
    overwrite: bool = False,
    skip_scoring: bool = False,
) -> dict:
    """
    Build visual candidate pool for all topics in a chapter.

    Parameters
    ----------
    subject       : e.g. "History"
    chapter_name  : e.g. "Gandhian Era First Phase"
    overwrite     : If False, skip topics that already have pending/approved assets.
    skip_scoring  : If True, save all candidates with score=5 (faster, for testing).

    Returns
    -------
    Summary dict.
    """
    print("=" * 60)
    print(f"[visual_builder] {subject} / {chapter_name}")
    print("=" * 60)

    pool = get_pool()

    # ── Get chapter ───────────────────────────────────────────────────────────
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
        raise ValueError(f"Chapter '{chapter_name}' not found. Run sheet_sync first.")

    chapter_id   = str(chapter["id"])
    subject_name = chapter["subject_name"]

    # ── Get topics ────────────────────────────────────────────────────────────
    async with pool.acquire() as conn:
        topics = await conn.fetch(
            """
            SELECT id, topic_text, topic_slug, order_index,
                   visual_type, search_queries
            FROM topics
            WHERE chapter_id = $1::uuid
            ORDER BY order_index
            """,
            chapter_id,
        )

    if not topics:
        raise ValueError(f"No topics found. Run sheet_sync + enrichment first.")

    stats = {
        "total_topics":     len(topics),
        "topics_processed": 0,
        "skipped":          0,
        "total_candidates": 0,
        "total_saved":      0,
        "serpapi_hits":     0,
        "wikimedia_hits":   0,
    }

    for i, topic in enumerate(topics, 1):
        topic_id      = str(topic["id"])
        topic_text    = topic["topic_text"]
        visual_type   = topic["visual_type"] or "photo"
        search_qs_raw = topic["search_queries"]
        search_queries = json.loads(search_qs_raw) if search_qs_raw else []

        if not search_queries:
            # Fallback queries if enrichment didn't run
            search_queries = [
                f"{topic_text} historical India",
                f"{topic_text} {chapter_name}",
            ]

        print(f"\n  [{i}/{len(topics)}] '{topic_text[:55]}' [{visual_type}]")

        # Check if already has assets
        if not overwrite:
            async with pool.acquire() as conn:
                asset_count = await conn.fetchval(
                    "SELECT COUNT(*) FROM assets WHERE topic_id = $1::uuid",
                    topic_id,
                )
            if asset_count > 0:
                print(f"    SKIP — already has {asset_count} assets")
                stats["skipped"] += 1
                continue

        # ── Fetch candidates ──────────────────────────────────────────────────
        all_candidates: list[dict] = []

        for query in search_queries[:4]:   # max 4 queries per topic
            print(f"    → SerpAPI: '{query[:50]}'")
            serp_results = _serpapi_search_images(query, num=10)
            if serp_results:
                all_candidates.extend(serp_results)
                stats["serpapi_hits"] += len(serp_results)
                print(f"      {len(serp_results)} results")
            else:
                # SerpAPI returned nothing → try Wikimedia
                print(f"      SerpAPI empty → Wikimedia fallback")
                wiki_results = _wikimedia_search_images(query, limit=10)
                all_candidates.extend(wiki_results)
                stats["wikimedia_hits"] += len(wiki_results)
                print(f"      {len(wiki_results)} Wikimedia results")

        # If SerpAPI gave < 5 total, supplement with Wikimedia
        if len(all_candidates) < 5:
            print(f"    → Wikimedia supplement (only {len(all_candidates)} so far)")
            for query in search_queries[:2]:
                wiki_results = _wikimedia_search_images(query, limit=10)
                all_candidates.extend(wiki_results)
                stats["wikimedia_hits"] += len(wiki_results)

        # Deduplicate
        all_candidates = _dedup_candidates(all_candidates)
        print(f"    Total candidates: {len(all_candidates)}")
        stats["total_candidates"] += len(all_candidates)

        if not all_candidates:
            print(f"    ✗ No candidates found for '{topic_text[:40]}'")
            continue

        # ── Score with Gemini Vision ──────────────────────────────────────────
        scored: list[dict] = []

        for j, candidate in enumerate(all_candidates[:MAX_CANDIDATES]):
            url = candidate["url"]

            if skip_scoring:
                scored.append({**candidate, "score": 5.0, "reason": "scoring_skipped"})
                continue

            print(f"    Scoring {j+1}/{min(len(all_candidates), MAX_CANDIDATES)}: {url[:60]}")
            result = _score_image_with_gemini(
                image_url=url,
                topic_text=topic_text,
                chapter_name=chapter_name,
                subject_name=subject_name,
                visual_type=visual_type,
            )
            score  = result["score"]
            reason = result["reason"]

            if not result["relevant"] or score < MIN_SCORE_TO_SAVE:
                print(f"      ✗ Score {score:.1f} — {reason[:60]}")
                continue

            scored.append({**candidate, "score": score, "reason": reason})
            print(f"      ✓ Score {score:.1f} — {reason[:60]}")

            # Small delay to avoid rate limits
            await asyncio.sleep(0.3)

        # Sort by score descending, keep top K
        scored.sort(key=lambda x: x["score"], reverse=True)
        top_candidates = scored[:TOP_K_PER_TOPIC]

        # ── Save to DB ────────────────────────────────────────────────────────
        saved = 0
        for candidate in top_candidates:
            try:
                await save_asset(
                    topic_id=topic_id,
                    asset_type=visual_type,
                    source_url=candidate["url"],
                    source=candidate["source"],
                    license=candidate.get("license"),
                    score=candidate["score"],
                    display_config={
                        "title":  candidate.get("title", ""),
                        "reason": candidate.get("reason", ""),
                    },
                )
                saved += 1
            except Exception as e:
                print(f"      ✗ DB save failed: {e}")

        stats["total_saved"] += saved
        stats["topics_processed"] += 1
        print(f"    ✓ Saved {saved} assets (top {TOP_K_PER_TOPIC} by score)")

        # Rate limit pause between topics
        await asyncio.sleep(1.0)

    print(f"\n[visual_builder] ✓ Done!")
    print(f"  Topics processed : {stats['topics_processed']}")
    print(f"  Skipped          : {stats['skipped']}")
    print(f"  Total candidates : {stats['total_candidates']}")
    print(f"  SerpAPI hits     : {stats['serpapi_hits']}")
    print(f"  Wikimedia hits   : {stats['wikimedia_hits']}")
    print(f"  Total saved      : {stats['total_saved']}")

    return stats


async def get_asset_summary(subject: str, chapter_name: str) -> list[dict]:
    """Return asset counts per topic for a chapter."""
    pool = get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT
                t.topic_text,
                t.visual_type,
                COUNT(a.id) FILTER (WHERE a.status = 'pending')  AS pending,
                COUNT(a.id) FILTER (WHERE a.status = 'approved') AS approved,
                COUNT(a.id) FILTER (WHERE a.status = 'rejected') AS rejected,
                ROUND(AVG(a.score)::numeric, 1) AS avg_score
            FROM topics t
            JOIN chapters c ON c.id = t.chapter_id
            JOIN subjects s ON s.id = c.subject_id
            LEFT JOIN assets a ON a.topic_id = t.id
            WHERE s.name = $1 AND c.name = $2
            GROUP BY t.id, t.topic_text, t.visual_type, t.order_index
            ORDER BY t.order_index
            """,
            subject, chapter_name,
        )
    return [dict(r) for r in rows]
