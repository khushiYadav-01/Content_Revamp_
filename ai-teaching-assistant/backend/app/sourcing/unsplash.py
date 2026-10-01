"""
app/sourcing/unsplash.py
─────────────────────────
Unsplash API — general / illustrative images (Section 6.4).

Used as fallback when Wikimedia Commons returns no results for a query.
Unsplash content is explicitly licensed for reuse (Unsplash License).

Test independently:
    cd backend
    python -c "
    from app.sourcing.unsplash import search_unsplash_images
    imgs = search_unsplash_images('ancient temple ruins', count=2)
    for img in imgs: print(img['url'])
    "
"""

import os
import requests
from dotenv import load_dotenv

load_dotenv()

_UNSPLASH_API   = "https://api.unsplash.com/search/photos"
_ACCESS_KEY     = os.getenv("UNSPLASH_ACCESS_KEY", "")
_TIMEOUT        = 10   # seconds


def search_unsplash_images(query: str, count: int = 3) -> list[dict]:
    """
    Search Unsplash for photos matching *query*.

    Parameters
    ----------
    query : Search phrase (e.g. "river delta geography")
    count : Number of images to return (max 30 per Unsplash API)

    Returns
    -------
    list of dicts:
        url         – "regular" resolution image URL
        source      – always "unsplash"
        description – alt text / description from Unsplash
        credit      – photographer name
    """
    if not _ACCESS_KEY:
        print("[unsplash] UNSPLASH_ACCESS_KEY not set — skipping.")
        return []

    try:
        response = requests.get(
            _UNSPLASH_API,
            params={"query": query, "per_page": count, "orientation": "landscape"},
            headers={"Authorization": f"Client-ID {_ACCESS_KEY}"},
            timeout=_TIMEOUT,
        )
        response.raise_for_status()
        results = response.json().get("results", [])
    except Exception as exc:
        print(f"[unsplash] Error for '{query}': {exc}")
        return []

    return [
        {
            "url":         r["urls"]["regular"],
            "source":      "unsplash",
            "description": r.get("alt_description") or r.get("description") or "",
            "credit":      r.get("user", {}).get("name", ""),
        }
        for r in results
    ]
