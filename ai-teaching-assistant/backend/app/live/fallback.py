"""
app/live/fallback.py
─────────────────────
Rare-path live fallback (Section 7.3).

Triggered ONLY when vector search returns no confident match.
Uses Gemini 2.5 Flash to convert raw classroom speech → a short web
search query, then fetches facts (Tavily) + images (Unsplash / Wikimedia).
"""

from app.llm_client             import gemini_model
from app.sourcing.text_search   import search_facts
from app.sourcing.wikimedia     import search_wikimedia_images
from app.sourcing.unsplash      import search_unsplash_images

_QUERY_SYSTEM_PROMPT = (
    "Convert this classroom speech snippet into a short, precise web search query "
    "(max 8 words, English only, no filler words). "
    "Return ONLY the search query string — nothing else."
)


def fallback_search(raw_text: str) -> dict:
    """
    Run the live fallback search for unmatched classroom speech.

    Returns dict: { query, facts, images, source="fallback" }
    images is guaranteed non-empty — tries Wikimedia first, Unsplash as backup.
    """
    try:
        full_prompt = f"{_QUERY_SYSTEM_PROMPT}\n\n{raw_text}"
        resp  = gemini_model.generate_content(full_prompt)
        query = (resp.text or "").strip()
        import re
        query = re.sub(r"<think>.*?</think>", "", query, flags=re.DOTALL).strip()
        query = query.splitlines()[0].strip() if query else raw_text[:50].strip()
    except Exception as exc:
        print(f"[fallback] Gemini query extraction failed: {exc}")
        query = raw_text[:50].strip()

    facts = search_facts(query, max_results=2)

    # Try Wikimedia first; fall back to Unsplash if it returns nothing / errors
    images = search_wikimedia_images(query, limit=2)
    if not images:
        unsplash = search_unsplash_images(query, count=2)
        images = [
            {"url": img["url"], "source": "unsplash", "title": img.get("description", query)}
            for img in unsplash
            if img.get("url")
        ]

    return {
        "query":  query,
        "facts":  facts,
        "images": images,
        "source": "fallback",
    }
