"""
scripts/embed_chapter.py
─────────────────────────
CLI runner for Stage 3b: Embeddings (multilingual-e5-large).

Usage:
    # Embed all topics for a chapter
    python -m scripts.embed_chapter --subject History --chapter "Gandhian Era First Phase"

    # Re-embed even if already done
    python -m scripts.embed_chapter --subject History --chapter "Gandhian Era First Phase" --overwrite

    # Show numpy matrix info without re-embedding
    python -m scripts.embed_chapter --subject History --chapter "Gandhian Era First Phase" --info
"""

import asyncio
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../.env"))

from app.db.postgres import connect_db, close_db
from app.prep.embedder_v2 import run_embed_chapter, load_chapter_matrix, get_numpy_path


async def main() -> None:
    parser = argparse.ArgumentParser(description="Stage 3b: Embeddings — multilingual-e5-large")
    parser.add_argument("--subject",   required=True, help="Subject name e.g. 'History'")
    parser.add_argument("--chapter",   required=True, help="Chapter name (must match sheet exactly)")
    parser.add_argument("--overwrite", action="store_true", help="Re-embed even if already done")
    parser.add_argument("--info",      action="store_true", help="Show numpy matrix info, don't re-embed")
    args = parser.parse_args()

    if args.info:
        npy_path = get_numpy_path(args.subject, args.chapter)
        if not npy_path.exists():
            print(f"✗ No matrix found at {npy_path}")
            print(f"  Run without --info to generate it.")
            return
        matrix, metadata = load_chapter_matrix(args.subject, args.chapter)
        print(f"\n── Numpy Matrix Info ─────────────────────────────────")
        print(f"  Path    : {npy_path}")
        print(f"  Shape   : {matrix.shape}  ({matrix.dtype})")
        print(f"  Topics  : {len(metadata)}")
        print(f"\n  Index  Slug                                   Topic")
        print(f"  {'─'*75}")
        for i, m in enumerate(metadata):
            print(f"  {i:<6} {m['topic_slug'][:40]:<42} {m['topic_text'][:30]}")
        return

    await connect_db()
    try:
        stats = await run_embed_chapter(
            subject=args.subject,
            chapter_name=args.chapter,
            overwrite=args.overwrite,
        )
        print("\n── Summary ──────────────────────────────")
        for k, v in stats.items():
            print(f"  {k:10}: {v}")
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
