"""
app/sourcing/content_fetcher.py
────────────────────────────────
Combined content fetcher used by the offline Prep pipeline.

Returns assets in the format:
    { "type": str, "url": str|None, "source": str, "display_config": dict }

All fields are guaranteed to be the correct Python type before returning
so no dict ever leaks into a Postgres text column.
"""

from app.sourcing.wikimedia    import search_wikimedia_images
from app.sourcing.unsplash     import search_unsplash_images
from app.sourcing.text_search  import search_facts
from app.sourcing.maps         import build_map_config


def _safe_str(v, default: str = "") -> str:
    """Return a guaranteed plain string — never a dict or None."""
    if v is None:          return default
    if isinstance(v, str): return v
    return default         # discard non-string values silently


def fetch_assets_for_concept(
    visual_query: str,
    visual_types: list[str],
) -> list[dict]:
    assets: list[dict] = []

    # ── Images / Persons ──────────────────────────────────────────────────────
    if "image" in visual_types or "person" in visual_types:
        wiki_images = search_wikimedia_images(visual_query, limit=2)
        for img in wiki_images:
            url = _safe_str(img.get("url"))
            if not url:
                continue
            assets.append({
                "type":           "image",
                "url":            url,
                "source":         _safe_str(img.get("source"), "wikimedia"),
                "display_config": {"title": _safe_str(img.get("title"))},
            })

        # Fallback to Unsplash if Wikimedia returned nothing
        if not wiki_images:
            unsplash_images = search_unsplash_images(visual_query, count=2)
            for img in unsplash_images:
                url = _safe_str(img.get("url"))
                if not url:
                    continue
                assets.append({
                    "type":           "image",
                    "url":            url,
                    "source":         _safe_str(img.get("source"), "unsplash"),
                    "display_config": {
                        "description": _safe_str(img.get("description")),
                        "credit":      _safe_str(img.get("credit")),
                    },
                })

    # ── Maps ──────────────────────────────────────────────────────────────────
    if "map" in visual_types:
        map_cfg = build_map_config(place_name=visual_query, lat=0.0, lng=0.0, zoom=5)
        assets.append({
            "type":           "map",
            "url":            None,
            "source":         "mapbox",
            "display_config": map_cfg,
        })

    # ── Timelines / Diagrams ──────────────────────────────────────────────────
    if "timeline" in visual_types or "diagram" in visual_types:
        facts = search_facts(visual_query, max_results=3)
        asset_type = "timeline" if "timeline" in visual_types else "diagram"
        for fact in facts:
            assets.append({
                "type":           asset_type,
                "url":            _safe_str(fact.get("url")),
                "source":         "tavily",
                "display_config": {
                    "title":   _safe_str(fact.get("title")),
                    "content": _safe_str(fact.get("content")),
                },
            })

    return assets
