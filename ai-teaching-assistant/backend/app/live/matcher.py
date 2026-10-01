"""
app/live/matcher.py
────────────────────
Subject-Filtered Semantic Matching + Debounce (Section 7.2).

Core design rules (from spec):
  • NO LLM calls in this hot path — only vector similarity search.
  • Filter by subject so cross-subject false matches are impossible.
  • Debounce: require 2 consecutive windows returning the SAME concept_id
    before switching the displayed card (prevents flickering).
  • THRESHOLD = 0.72 cosine similarity; below → fallback_needed.

The CURRENT_STATE dict is module-level (one per server process). For
multi-worker deployments this should be moved to Redis, but for MVP
a single Uvicorn worker is fine.
"""

from app.prep.embedder    import embed_text
from app.db.vector_store  import search

# ── Matching state (per lecture session) ─────────────────────────────────────
CURRENT_STATE: dict = {
    "displayed_concept_id": None,
    "pending_match":        None,
    "pending_count":        0,
}

# Cosine similarity threshold
THRESHOLD: float = 0.72


def reset_state() -> None:
    """Reset matching state — call at the start of each new lecture session."""
    CURRENT_STATE["displayed_concept_id"] = None
    CURRENT_STATE["pending_match"]        = None
    CURRENT_STATE["pending_count"]        = 0


def match_transcript_window(
    window_text: str,
    current_subject: str,
) -> dict | None:
    """
    Match a rolling transcript window to a pre-indexed concept.

    Returns
    -------
    None                              — debounce / already showing this card
    {"source": "fallback_needed", …}  — no confident match
    {"source": "matched", …}          — confirmed match, switch card
    """
    # 1. Embed the transcript window
    query_embedding = embed_text(window_text)

    # 2. Subject-filtered vector search (no LLM)
    result = search(query_embedding, subject=current_subject, top_k=1)

    # 3. Check if any results came back
    if not result["ids"] or not result["ids"][0]:
        return {"source": "fallback_needed", "raw_text": window_text}

    concept_id = result["ids"][0][0]
    distance   = result["distances"][0][0]

    # 4. Threshold check
    if distance > (1.0 - THRESHOLD):
        return {"source": "fallback_needed", "raw_text": window_text}

    # 5. Debounce: require 2 consecutive windows to agree before switching
    if concept_id == CURRENT_STATE["pending_match"]:
        CURRENT_STATE["pending_count"] += 1
    else:
        CURRENT_STATE["pending_match"] = concept_id
        CURRENT_STATE["pending_count"] = 1

    # 6. Confirmed match — switch only if different from what's displayed
    if (
        CURRENT_STATE["pending_count"] >= 2
        and concept_id != CURRENT_STATE["displayed_concept_id"]
    ):
        CURRENT_STATE["displayed_concept_id"] = concept_id
        return {
            "source":     "matched",
            "concept_id": concept_id,
            "metadata":   result["metadatas"][0][0],
            "distance":   distance,
        }

    return None
