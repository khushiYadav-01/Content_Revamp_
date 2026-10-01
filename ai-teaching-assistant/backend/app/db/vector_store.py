"""
app/db/vector_store.py
──────────────────────
ChromaDB wrapper — ONE single persistent collection: all_concepts.

Every concept from every subject/lecture goes into this single collection,
distinguished ONLY by a "subject" field in its metadata.
No separate daily-focus index, no chapter/date tags (per spec Section 4.1).

The concept_id written here MUST match concepts.id in Postgres so that a
vector search result can immediately fetch full details from the relational DB.
"""

import os
import uuid
import chromadb
from dotenv import load_dotenv

load_dotenv()

# ── Persistent client stores data on disk at VECTOR_DB_PATH ──────────────────
_DB_PATH = os.getenv("VECTOR_DB_PATH", "./chroma_data")
chroma_client = chromadb.PersistentClient(path=_DB_PATH)

# ONE collection for all subjects / all lectures
collection = chroma_client.get_or_create_collection(
    name="all_concepts",
    metadata={"hnsw:space": "cosine"},   # cosine similarity is natural for embeddings
)


# ── Write ─────────────────────────────────────────────────────────────────────

def add_concept(concept: dict, embedding: list[float]) -> str:
    """
    Store a concept's embedding + metadata in the vector DB.

    Parameters
    ----------
    concept : dict
        Must contain keys: title, subject, summary, visual_type (list[str]).
        May optionally contain a pre-assigned concept_id (UUID string).
    embedding : list[float]
        The embedding vector for (summary + trigger_phrases).

    Returns
    -------
    str
        The concept_id that was written (matches Postgres concepts.id).
    """
    concept_id: str = concept.get("concept_id") or str(uuid.uuid4())

    collection.add(
        embeddings=[embedding],
        documents=[concept["summary"]],
        metadatas=[{
            "title":       concept["title"],
            "subject":     concept["subject"],   # ONLY tag used for filtering
            "visual_type": ",".join(concept.get("visual_type", [])),
        }],
        ids=[concept_id],
    )
    return concept_id


# ── Read ──────────────────────────────────────────────────────────────────────

def search(
    query_embedding: list[float],
    subject: str,
    top_k: int = 1,
) -> dict:
    """
    Semantic search filtered to a single subject.

    Returns the raw ChromaDB result dict which contains:
      - ids        : [[concept_id, ...]]
      - distances  : [[float, ...]]        (0 = identical, 2 = opposite for cosine)
      - metadatas  : [[{title, subject, visual_type}, ...]]
      - documents  : [[summary_text, ...]]
    """
    return collection.query(
        query_embeddings=[query_embedding],
        where={"subject": subject},   # narrows search to the current subject only
        n_results=top_k,
        include=["distances", "metadatas", "documents"],
    )


def get_collection_count() -> int:
    """Utility: return total number of concepts indexed."""
    return collection.count()


def delete_concept(concept_id: str) -> None:
    """Remove a concept by ID (used during feedback correction if needed)."""
    collection.delete(ids=[concept_id])
