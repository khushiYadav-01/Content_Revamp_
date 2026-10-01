"""
app/prep/embedder.py
─────────────────────
Embedding generation via sentence-transformers (local, no API key).

Model : all-MiniLM-L6-v2  (384 dimensions)
Source: Hugging Face — cached locally after first download (~22 MB)
Key   : none required

WHY LOCAL?
The penpencil MiniMax gateway has no embedding model. The /embeddings
endpoint returns {vectors: null} with code 1002 (rate limit) even with
valid auth. sentence-transformers runs entirely in-process.

The embedding is computed over:
    concept["summary"] + " " + " ".join(concept["trigger_phrases"])

This gives the vector both semantic density (summary) and speech-pattern
coverage (trigger phrases), so live classroom windows match well.
"""

from app.llm_client import embed_model


def embed_text(text: str) -> list[float]:
    """
    Embed a single string and return a list[float] vector (384 dims).

    Parameters
    ----------
    text : Any string — concept summary, trigger phrase, or live transcript
    """
    vec = embed_model.encode(text, convert_to_numpy=True)
    return vec.tolist()


def embed_concept(concept: dict) -> list[float]:
    """
    Build the canonical embedding for a concept dict.

    Combines summary + trigger_phrases so both semantic description
    and natural spoken phrases are captured in one vector.
    """
    summary         = concept.get("summary", "")
    trigger_phrases = concept.get("trigger_phrases", [])
    combined        = (summary + " " + " ".join(trigger_phrases)).strip()
    return embed_text(combined)


def embed_batch(texts: list[str]) -> list[list[float]]:
    """
    Embed multiple texts in one forward pass (significantly faster than
    calling embed_text() in a loop for large batches).

    Parameters
    ----------
    texts : list of strings

    Returns
    -------
    list of 384-dim float vectors, same order as input
    """
    if not texts:
        return []
    vecs = embed_model.encode_batch(texts, convert_to_numpy=True)
    return [v.tolist() for v in vecs]
