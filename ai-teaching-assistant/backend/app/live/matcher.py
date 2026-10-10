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

# Cosine similarity threshold — must reach this to show a PPT concept card
THRESHOLD: float = 0.72

# Noise floor — set equal to THRESHOLD so fallback zone is eliminated.
# Every transcript either matches a PPT concept (≥ 0.72) or shows nothing.
# Raise THRESHOLD if you still get weak matches; lower it if real topics are missed.
NOISE_FLOOR: float = 0.72

# Minimum words in transcript window before we even attempt matching
MIN_WORDS: int = 5

# Short filler words / noise phrases that should never trigger matching
_NOISE_PHRASES: set = {
    "", "um", "uh", "hmm", "hm", "ah", "oh", "okay", "ok", "yes", "no",
    "yeah", "yep", "nope", "the", "a", "an", "ha", "haha", "hi", "hello",
    "bye", "hey", "so", "like", "right", "sure", "good", "nice",
    "haan", "nahi", "bas", "acha", "theek", "theek hai", "haan ji",
}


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
    None                              — noise / debounce / already showing this card
    {"source": "fallback_needed", …}  — speech detected but no confident PPT match
    {"source": "matched", …}          — confirmed match, switch card
    """
    # 1. Pre-filter: reject obvious noise / filler before any embedding
    cleaned = window_text.strip()
    if cleaned.lower() in _NOISE_PHRASES:
        return None   # single filler word — ignore silently

    words = cleaned.split()
    if len(words) < MIN_WORDS:
        return None   # too few words to be meaningful classroom speech

    # 2. Embed the transcript window
    query_embedding = embed_text(cleaned)

    # 3. Subject-filtered vector search (no LLM)
    result = search(query_embedding, subject=current_subject, top_k=1)

    # 4. Check if any results came back
    if not result["ids"] or not result["ids"][0]:
        return None   # empty index — nothing to show

    concept_id = result["ids"][0][0]
    distance   = result["distances"][0][0]
    similarity = 1.0 - distance

    # 5. Noise floor check — very low similarity means background noise / off-topic
    #    Return None (show nothing) instead of triggering a web fallback
    if similarity < NOISE_FLOOR:
        return None

    # 6. PPT match threshold check — between NOISE_FLOOR and THRESHOLD → fallback
    if similarity < THRESHOLD:
        return {"source": "fallback_needed", "raw_text": cleaned}

    # 7. Debounce: require 2 consecutive windows to agree before switching
    if concept_id == CURRENT_STATE["pending_match"]:
        CURRENT_STATE["pending_count"] += 1
    else:
        CURRENT_STATE["pending_match"] = concept_id
        CURRENT_STATE["pending_count"] = 1

    # 8. Confirmed match — switch only if different from what's displayed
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
