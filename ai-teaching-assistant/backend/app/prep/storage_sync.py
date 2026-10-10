"""
app/prep/storage_sync.py
─────────────────────────
Stage 3d: Upload approved/pending assets to Supabase Storage and get CDN URLs.

Flow:
  1. Read all assets with status='pending' and no cdn_url (not yet uploaded)
  2. Download the image from source_url
  3. Upload to Supabase Storage bucket (visual-assets)
     Path: {subject}/{chapter_slug}/{topic_slug}/{asset_id}.{ext}
  4. Get public CDN URL from Supabase
  5. Update assets table: cdn_url = <url>

Only uploads — never deletes from Supabase. If cdn_url already set, skip.
Run this after build_visuals (before or after review — your choice).
Running before review lets the review screen show CDN-hosted images (faster).

Usage:
  from app.prep.storage_sync import run_storage_sync
  await run_storage_sync(subject="History", chapter_name="Gandhian Era First Phase")
"""

from __future__ import annotations

import os
import re
import mimetypes
import requests
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
load_dotenv()

from app.db.postgres import get_pool, update_asset_status

# ── Supabase config ───────────────────────────────────────────────────────────
SUPABASE_URL         = os.getenv("SUPABASE_URL", "")
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_KEY", "")
SUPABASE_BUCKET      = os.getenv("SUPABASE_BUCKET", "visual-assets")
REQUEST_TIMEOUT      = 30

# ── Supabase Storage REST helpers ─────────────────────────────────────────────

def _storage_headers() -> dict:
    return {
        "Authorization": f"Bearer {SUPABASE_SERVICE_KEY}",
        "apikey":        SUPABASE_SERVICE_KEY,
    }


def _upload_to_supabase(
    file_bytes: bytes,
    storage_path: str,
    content_type: str = "image/jpeg",
) -> str:
    """
    Upload bytes to Supabase Storage.
    Returns the public CDN URL on success.
    Raises RuntimeError on failure.
    """
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        raise RuntimeError(
            "SUPABASE_URL and SUPABASE_SERVICE_KEY must be set in .env"
        )

    upload_url = f"{SUPABASE_URL}/storage/v1/object/{SUPABASE_BUCKET}/{storage_path}"

    headers = {
        **_storage_headers(),
        "Content-Type":  content_type,
        "x-upsert":      "true",   # overwrite if already exists
    }

    resp = requests.post(
        upload_url,
        data=file_bytes,
        headers=headers,
        timeout=REQUEST_TIMEOUT,
    )

    if resp.status_code not in (200, 201):
        raise RuntimeError(
            f"Supabase upload failed [{resp.status_code}]: {resp.text[:200]}"
        )
    cdn_url = f"{SUPABASE_URL}/storage/v1/object/public/{SUPABASE_BUCKET}/{storage_path}"
    return cdn_url


def _download_image(url: str) -> tuple[bytes, str]:
    """
    Download image from URL.
    Returns (bytes, content_type).
    """
    resp = requests.get(
        url,
        timeout=REQUEST_TIMEOUT,
        headers={"User-Agent": "Mozilla/5.0"},
        stream=False,
    )
    resp.raise_for_status()
    content_type = resp.headers.get("Content-Type", "image/jpeg").split(";")[0].strip()
    return resp.content, content_type


def _ext_from_content_type(content_type: str, url: str) -> str:
    """Get file extension from content type or URL."""
    ext_map = {
        "image/jpeg": ".jpg",
        "image/png":  ".png",
        "image/webp": ".webp",
        "image/gif":  ".gif",
        "image/bmp":  ".bmp",
    }
    if content_type in ext_map:
        return ext_map[content_type]
    # Try from URL
    url_path = url.split("?")[0].lower()
    for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
        if url_path.endswith(ext):
            return ext.replace(".jpeg", ".jpg")
    return ".jpg"


def _storage_path(
    subject: str,
    chapter_name: str,
    topic_slug: str,
    asset_id: str,
    ext: str,
) -> str:
    """
    Build the Supabase storage path for an asset.
    e.g. History/history__gandhian_era/histor_champaran_satyagraha/abc123.jpg
    """
    def clean(s: str) -> str:
        s = s.lower().strip()
        s = re.sub(r"[^a-z0-9\s_]", "", s)
        s = re.sub(r"\s+", "_", s)
        return s[:50]

    subj_clean    = clean(subject)
    chapter_clean = clean(chapter_name)
    return f"{subj_clean}/{chapter_clean}/{topic_slug}/{asset_id}{ext}"


# ── Main sync function ────────────────────────────────────────────────────────

async def run_storage_sync(
    subject: str,
    chapter_name: str,
    status_filter: str = "pending",   # "pending" | "approved" | "all"
) -> dict:
    """
    Upload assets to Supabase Storage and update cdn_url.

    Parameters
    ----------
    subject       : e.g. "History"
    chapter_name  : e.g. "Gandhian Era First Phase"
    status_filter : Which assets to upload — "pending", "approved", or "all"

    Returns
    -------
    Summary dict.
    """
    print("=" * 60)
    print(f"[storage_sync] {subject} / {chapter_name}")
    print("=" * 60)

    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        print("[storage_sync] ✗ SUPABASE_URL / SUPABASE_SERVICE_KEY not set in .env")
        return {"error": "missing_credentials"}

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
        raise ValueError(f"Chapter '{chapter_name}' not found for '{subject}'.")

    chapter_id = str(chapter["id"])

    # ── Get assets to upload ──────────────────────────────────────────────────
    status_clause = (
        "AND a.status IN ('pending', 'approved')"
        if status_filter == "all"
        else f"AND a.status = '{status_filter}'"
    )

    async with pool.acquire() as conn:
        assets = await conn.fetch(
            f"""
            SELECT a.id, a.source_url, a.asset_type, a.cdn_url,
                   t.topic_slug, t.topic_text
            FROM assets a
            JOIN topics t ON t.id = a.topic_id
            WHERE t.chapter_id = $1::uuid
              AND a.source_url IS NOT NULL
              AND a.cdn_url IS NULL
              {status_clause}
            ORDER BY t.order_index, a.score DESC
            """,
            chapter_id,
        )

    if not assets:
        print(f"[storage_sync] Nothing to upload — all assets already have CDN URLs")
        return {"uploaded": 0, "skipped": 0, "failed": 0}

    print(f"[storage_sync] {len(assets)} assets to upload")

    stats = {"uploaded": 0, "skipped": 0, "failed": 0}

    for i, asset in enumerate(assets, 1):
        asset_id   = str(asset["id"])
        source_url = asset["source_url"]
        topic_slug = asset["topic_slug"]
        topic_text = asset["topic_text"]

        print(f"  [{i}/{len(assets)}] '{topic_text[:40]}' — {source_url[:60]}")

        try:
            # Download from source
            image_bytes, content_type = _download_image(source_url)
            ext          = _ext_from_content_type(content_type, source_url)
            storage_path = _storage_path(subject, chapter_name, topic_slug, asset_id, ext)

            # Upload to Supabase
            cdn_url = _upload_to_supabase(image_bytes, storage_path, content_type)

            # Update DB
            await update_asset_status(asset_id, "approved", cdn_url=cdn_url)

            print(f"    ✓ Uploaded → {cdn_url[:70]}")
            stats["uploaded"] += 1

        except requests.RequestException as e:
            print(f"    ✗ Download failed: {e}")
            stats["failed"] += 1
        except RuntimeError as e:
            print(f"    ✗ Upload failed: {e}")
            stats["failed"] += 1
        except Exception as e:
            print(f"    ✗ Unexpected error: {e}")
            stats["failed"] += 1

    print(f"\n[storage_sync] ✓ Done!")
    print(f"  Uploaded : {stats['uploaded']}")
    print(f"  Failed   : {stats['failed']}")
    return stats


async def run_storage_sync_all(subject: str) -> dict:
    """Upload all pending assets for all chapters of a subject."""
    pool = get_pool()
    async with pool.acquire() as conn:
        chapters = await conn.fetch(
            """
            SELECT c.name
            FROM chapters c
            JOIN subjects s ON s.id = c.subject_id
            WHERE s.name = $1
            ORDER BY c.name
            """,
            subject,
        )

    total_stats = {"uploaded": 0, "failed": 0}
    for ch in chapters:
        try:
            s = await run_storage_sync(subject, ch["name"])
            total_stats["uploaded"] += s.get("uploaded", 0)
            total_stats["failed"]   += s.get("failed", 0)
        except Exception as e:
            print(f"[storage_sync] ERROR for '{ch['name']}': {e}")

    return total_stats
