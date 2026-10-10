"""
app/prep/embedder_v2.py
────────────────────────
Stage 3b: Embeddings using multilingual-e5-large.

For each topic in a chapter:
  1. Collect all text to embed:
       - topic_text itself
       - all aliases (from topic_aliases table)
       - all sample lines (from topic_lines table)
  2. Embed each text with multilingual-e5-large (prefix: "passage: " for indexing)
  3. Average all embeddings → single master embedding per topic
  4. Save master embedding to topic_embeddings table
  5. Update topic_lines table with individual line embeddings
  6. Save chapter numpy matrix → embeddings/{subject}/{chapter_slug}.npy
     Also save companion metadata JSON → embeddings/{subject}/{chapter_slug}.json

The numpy .npy file is what the live matcher loads into memory at class start.
Format:
  .npy  — shape (n_topics, 1024), float32
  .json — [{topic_id, topic_slug, topic_text, order_index}, ...]  aligned with rows

multilingual-e5-large details:
  - Model: intfloat/multilingual-e5-large
  - Dims: 1024
  - Supports: English, Hindi, 100+ languages
  - Prefix for indexing (passages): "passage: "
  - Prefix for queries (live matching): "query: "
  - Downloaded once to ~/.cache/huggingface/ (~1GB)

Usage:
  from app.prep.embedder_v2 import run_embed_chapter
  await run_embed_chapter(subject="History", chapter_name="Gandhian Era First Phase")
"""

from __future__ import annotations

import os
import json
import asyncio
import re
from pathlib import Path
from typing import Optional

import numpy as np
from dotenv import load_dotenv
load_dotenv()

from app.db.postgres import get_pool, save_topic_embedding

# ── Config ────────────────────────────────────────────────────────────────────
MODEL_NAME     = os.getenv("LOCAL_EMBEDDING_MODEL", "intfloat/multilingual-e5-small")
# Dim: large=1024, small=384. Adjust based on model selected.
EMBEDDING_DIM  = 1024 if "large" in MODEL_NAME else 384
EMBEDDINGS_DIR = Path(os.path.dirname(__file__)) / ".." / ".." / "embeddings"

# multilingual-e5 requires these prefixes for best accuracy
PASSAGE_PREFIX = "passage: "   # used when indexing (offline)
QUERY_PREFIX   = "query: "     # used when matching live transcript

# ── Lazy model loader ─────────────────────────────────────────────────────────
_model = None

def _get_model():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer
        print(f"[embedder_v2] Loading model: {MODEL_NAME}")
        print(f"[embedder_v2] (First run downloads ~1GB to ~/.cache/huggingface/)")
        _model = SentenceTransformer(MODEL_NAME)
        print(f"[embedder_v2] Model loaded OK")
    return _model


def embed_passages(texts: list[str], batch_size: int = 32) -> np.ndarray:
    """
    Embed a list of passage texts (for indexing).
    Returns float32 array of shape (len(texts), 1024), L2-normalised.
    """
    if not texts:
        return np.zeros((0, EMBEDDING_DIM), dtype=np.float32)

    model    = _get_model()
    prefixed = [f"{PASSAGE_PREFIX}{t}" for t in texts]
    embs     = model.encode(
        prefixed,
        batch_size=batch_size,
        normalize_embeddings=True,
        show_progress_bar=len(texts) > 10,
        convert_to_numpy=True,
    )
    return embs.astype(np.float32)


def embed_query(text: str) -> np.ndarray:
    """
    Embed a single query text (for live matching).
    Returns float32 array of shape (1024,), L2-normalised.
    """
    model    = _get_model()
    prefixed = f"{QUERY_PREFIX}{text}"
    emb      = model.encode(
        [prefixed],
        normalize_embeddings=True,
        convert_to_numpy=True,
    )
    return emb[0].astype(np.float32)


def _average_embeddings(embs: np.ndarray) -> np.ndarray:
    """Average multiple embeddings and re-normalise."""
    if len(embs) == 0:
        return np.zeros(EMBEDDING_DIM, dtype=np.float32)
    avg  = embs.mean(axis=0)
    norm = np.linalg.norm(avg)
    if norm > 0:
        avg = avg / norm
    return avg.astype(np.float32)


def _chapter_slug(subject: str, chapter_name: str) -> str:
    """Generate filesystem-safe slug for the chapter."""
    def clean(s: str) -> str:
        s = s.lower().strip()
        s = re.sub(r"[^a-z0-9\s]", "", s)
        s = re.sub(r"\s+", "_", s)
        return s[:60]
    return f"{clean(subject)}__{clean(chapter_name)}"


# ── Main embed function ───────────────────────────────────────────────────────

async def run_embed_chapter(
    subject: str,
    chapter_name: str,
    overwrite: bool = False,
) -> dict:
    """
    Embed all topics for a chapter and save numpy matrix + DB records.

    Parameters
    ----------
    subject      : e.g. "History"
    chapter_name : e.g. "Gandhian Era First Phase"
    overwrite    : If False, skip topics that already have embeddings.

    Returns
    -------
    Summary dict.
    """
    print("=" * 60)
    print(f"[embedder_v2] {subject} / {chapter_name}")
    print("=" * 60)

    pool = get_pool()

    # ── Step 1: Get chapter ───────────────────────────────────────────────────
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
        raise ValueError(f"Chapter '{chapter_name}' not found. Run sheet_sync first.")

    chapter_id = str(chapter["id"])

    # ── Step 2: Load topics with their aliases and lines ──────────────────────
    async with pool.acquire() as conn:
        topics = await conn.fetch(
            """
            SELECT t.id, t.topic_text, t.topic_slug, t.order_index
            FROM topics t
            WHERE t.chapter_id = $1::uuid
            ORDER BY t.order_index
            """,
            chapter_id,
        )

    if not topics:
        raise ValueError(f"No topics found for '{chapter_name}'. Run sheet_sync first.")

    print(f"[embedder_v2] {len(topics)} topics to embed")

    stats = {
        "total":    len(topics),
        "embedded": 0,
        "skipped":  0,
        "failed":   0,
    }

    # ── Step 3: Embed each topic ──────────────────────────────────────────────
    topic_master_embs: list[tuple[str, str, str, int, np.ndarray]] = []
    # (topic_id, topic_slug, topic_text, order_index, master_embedding)

    for i, topic in enumerate(topics, 1):
        topic_id   = str(topic["id"])
        topic_text = topic["topic_text"]
        topic_slug = topic["topic_slug"]
        order_idx  = topic["order_index"]

        # Check if already embedded
        if not overwrite:
            async with pool.acquire() as conn:
                existing = await conn.fetchrow(
                    "SELECT id FROM topic_embeddings WHERE topic_id = $1::uuid AND model_name = $2",
                    topic_id, MODEL_NAME,
                )
            if existing:
                print(f"  [{i}/{len(topics)}] SKIP '{topic_text[:50]}' (already embedded)")
                stats["skipped"] += 1
                # Still need its embedding for numpy matrix
                emb_row = await pool.acquire().__aenter__()
                async with pool.acquire() as conn:
                    emb_row = await conn.fetchrow(
                        "SELECT embedding::text FROM topic_embeddings WHERE topic_id = $1::uuid AND model_name = $2",
                        topic_id, MODEL_NAME,
                    )
                if emb_row and emb_row["embedding"]:
                    emb = np.array(json.loads(emb_row["embedding"]), dtype=np.float32)
                    topic_master_embs.append((topic_id, topic_slug, topic_text, order_idx, emb))
                continue

        print(f"  [{i}/{len(topics)}] Embedding: '{topic_text[:55]}'")

        try:
            # Gather all texts for this topic
            async with pool.acquire() as conn:
                aliases = await conn.fetch(
                    "SELECT alias_text FROM topic_aliases WHERE topic_id = $1::uuid",
                    topic_id,
                )
                lines = await conn.fetch(
                    "SELECT id, line_text FROM topic_lines WHERE topic_id = $1::uuid",
                    topic_id,
                )

            all_texts = [topic_text]
            all_texts += [r["alias_text"] for r in aliases]
            line_texts = [r["line_text"] for r in lines]
            all_texts += line_texts

            # Remove duplicates while preserving order
            seen = set()
            unique_texts = []
            for t in all_texts:
                if t.lower() not in seen:
                    seen.add(t.lower())
                    unique_texts.append(t)

            # Embed all texts as passages
            embs = embed_passages(unique_texts)

            # Compute master embedding (average of all)
            master_emb = _average_embeddings(embs)

            # Save master embedding to DB
            await save_topic_embedding(topic_id, master_emb.tolist(), MODEL_NAME)

            # Update line embeddings in DB
            if lines and len(embs) > 0:
                # Line embeddings start after topic_text + aliases
                n_aliases   = len([r["alias_text"] for r in aliases])
                line_offset = 1 + n_aliases   # 1 for topic_text itself
                async with pool.acquire() as conn:
                    for j, line_row in enumerate(lines):
                        emb_idx = line_offset + j
                        if emb_idx < len(embs):
                            line_emb     = embs[emb_idx]
                            line_emb_str = f"[{','.join(str(x) for x in line_emb.tolist())}]"
                            await conn.execute(
                                "UPDATE topic_lines SET embedding = $1::vector WHERE id = $2::uuid",
                                line_emb_str, line_row["id"],
                            )

            topic_master_embs.append((topic_id, topic_slug, topic_text, order_idx, master_emb))
            stats["embedded"] += 1
            print(f"    ✓ {len(unique_texts)} texts embedded, dim={master_emb.shape}")

        except Exception as e:
            print(f"    ✗ Failed: {e}")
            stats["failed"] += 1
            # Add zero embedding as placeholder so matrix stays aligned
            topic_master_embs.append((
                topic_id, topic_slug, topic_text, order_idx,
                np.zeros(EMBEDDING_DIM, dtype=np.float32),
            ))

    # ── Step 4: Save numpy matrix ─────────────────────────────────────────────
    if topic_master_embs:
        await _save_numpy_matrix(subject, chapter_name, topic_master_embs)

    print(f"\n[embedder_v2] ✓ Done!")
    print(f"  Total   : {stats['total']}")
    print(f"  Embedded: {stats['embedded']}")
    print(f"  Skipped : {stats['skipped']}")
    print(f"  Failed  : {stats['failed']}")

    return stats


async def _save_numpy_matrix(
    subject: str,
    chapter_name: str,
    topic_embs: list[tuple],
) -> str:
    """
    Save (n_topics, 1024) numpy matrix + companion JSON metadata.

    Returns path to .npy file.
    """
    # Sort by order_index so matrix rows align with topic order
    topic_embs_sorted = sorted(topic_embs, key=lambda x: x[3])

    matrix   = np.stack([t[4] for t in topic_embs_sorted], axis=0).astype(np.float32)
    metadata = [
        {
            "topic_id":    t[0],
            "topic_slug":  t[1],
            "topic_text":  t[2],
            "order_index": t[3],
        }
        for t in topic_embs_sorted
    ]

    # Create directory
    subj_dir = EMBEDDINGS_DIR / subject.replace("/", "_")
    subj_dir.mkdir(parents=True, exist_ok=True)

    slug     = _chapter_slug(subject, chapter_name)
    npy_path = subj_dir / f"{slug}.npy"
    json_path = subj_dir / f"{slug}.json"

    np.save(str(npy_path), matrix)
    json_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n[embedder_v2] Numpy matrix saved:")
    print(f"  Shape : {matrix.shape}")
    print(f"  .npy  : {npy_path}")
    print(f"  .json : {json_path}")

    return str(npy_path)


# ── Load chapter matrix (used by live matcher) ────────────────────────────────

def load_chapter_matrix(subject: str, chapter_name: str) -> tuple[np.ndarray, list[dict]]:
    """
    Load the pre-computed numpy matrix for a chapter into memory.

    Returns
    -------
    matrix   : np.ndarray of shape (n_topics, 1024), float32
    metadata : list of {topic_id, topic_slug, topic_text, order_index}

    Raises FileNotFoundError if matrix not found (run embed_chapter first).
    """
    subj_dir  = EMBEDDINGS_DIR / subject.replace("/", "_")
    slug      = _chapter_slug(subject, chapter_name)
    npy_path  = subj_dir / f"{slug}.npy"
    json_path = subj_dir / f"{slug}.json"

    if not npy_path.exists():
        raise FileNotFoundError(
            f"Numpy matrix not found for '{subject}/{chapter_name}'. "
            f"Run: python -m scripts.embed_chapter --subject '{subject}' --chapter '{chapter_name}'"
        )

    matrix   = np.load(str(npy_path)).astype(np.float32)
    metadata = json.loads(json_path.read_text(encoding="utf-8"))

    return matrix, metadata


def get_numpy_path(subject: str, chapter_name: str) -> Path:
    """Return the expected .npy path for a chapter (may not exist yet)."""
    subj_dir = EMBEDDINGS_DIR / subject.replace("/", "_")
    slug     = _chapter_slug(subject, chapter_name)
    return subj_dir / f"{slug}.npy"
