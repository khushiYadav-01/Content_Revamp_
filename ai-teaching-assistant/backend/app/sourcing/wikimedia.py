"""
app/sourcing/wikimedia.py
──────────────────────────
Wikimedia Commons API — historical / educational images.
Uses a proper browser User-Agent to avoid 403 Forbidden responses.
Falls back gracefully — caller should use Unsplash when this returns [].
"""

import requests

_COMMONS_API = "https://commons.wikimedia.org/w/api.php"
_TIMEOUT     = 8

# Wikimedia blocks requests without a meaningful User-Agent
_HEADERS = {
    "User-Agent": "AITeachingAssistant/1.0 (educational project; contact@example.com) python-requests/2.x"
}


def search_wikimedia_images(query: str, limit: int = 3) -> list[dict]:
    """
    Search Wikimedia Commons for images matching *query*.
    Returns [] on any error — caller should fall back to Unsplash.
    """
    try:
        search_resp = requests.get(
            _COMMONS_API,
            params={
                "action":      "query",
                "format":      "json",
                "list":        "search",
                "srsearch":    query,
                "srnamespace": 6,
                "srlimit":     limit,
            },
            headers=_HEADERS,
            timeout=_TIMEOUT,
        )
        search_resp.raise_for_status()
        pages = search_resp.json().get("query", {}).get("search", [])
    except Exception as exc:
        print(f"[wikimedia] Search error for '{query}': {exc}")
        return []

    images: list[dict] = []
    for page in pages:
        title = page["title"]
        try:
            info_resp = requests.get(
                _COMMONS_API,
                params={
                    "action":  "query",
                    "format":  "json",
                    "titles":  title,
                    "prop":    "imageinfo",
                    "iiprop":  "url",
                },
                headers=_HEADERS,
                timeout=_TIMEOUT,
            )
            info_resp.raise_for_status()
            pages_info = info_resp.json().get("query", {}).get("pages", {})
            for _, page_data in pages_info.items():
                if "imageinfo" in page_data:
                    image_url = page_data["imageinfo"][0]["url"]
                    images.append({
                        "url":    image_url,
                        "source": "wikimedia",
                        "title":  title,
                    })
        except Exception as exc:
            print(f"[wikimedia] ImageInfo error for '{title}': {exc}")
            continue

    return images
