"""
app/sourcing/text_search.py
────────────────────────────
Tavily API — ready-made text / facts search (Section 6.2).

No manual web scraping. One API call returns clean, structured results
with title, URL, and a content snippet for each result.

Test independently:
    cd backend
    python -c "
    from app.sourcing.text_search import search_facts
    results = search_facts('Battle of Plassey 1757', max_results=2)
    for r in results: print(r['title'], '-', r['url'])
    "
"""

import os
from tavily import TavilyClient
from dotenv import load_dotenv

load_dotenv()

_tavily_client = TavilyClient(api_key=os.getenv("TAVILY_API_KEY", ""))


def search_facts(query: str, max_results: int = 3) -> list[dict]:
    """
    Search for textual facts / articles related to a query.

    Parameters
    ----------
    query       : Natural-language search query (e.g. "Gandhi Salt March 1930")
    max_results : Max number of results to return (default 3)

    Returns
    -------
    list of dicts, each containing:
        title   – page title
        url     – source URL
        content – snippet of relevant text
        score   – relevance score (float, higher = more relevant)
    """
    try:
        result = _tavily_client.search(
            query,
            max_results=max_results,
            search_depth="basic",      # "basic" is fast; use "advanced" for richer excerpts
        )
        return result.get("results", [])
    except Exception as exc:
        print(f"[text_search] Tavily error for '{query}': {exc}")
        return []
