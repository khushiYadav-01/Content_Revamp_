"""
scripts/slides_ingest.py
─────────────────────────
CLI runner for Stage 2: Slides Ingestion & Topic Mapping.

Usage:
    # Ingest slides for one chapter (uses Google Slides API by default)
    python -m scripts.slides_ingest --subject History --chapter "Gandhian Era First Phase"

    # Force PPTX download instead of API
    python -m scripts.slides_ingest --subject History --chapter "Gandhian Era First Phase" --no-api

    # List unmapped slides after ingest
    python -m scripts.slides_ingest --subject History --chapter "Gandhian Era First Phase" --list-unmapped
"""

import asyncio
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../.env"))

from app.db.postgres import connect_db, close_db
from app.prep.slides_ingest import run_slides_ingest, list_unmapped_slides


async def main() -> None:
    parser = argparse.ArgumentParser(description="Stage 2: Slides Ingestion")
    parser.add_argument("--subject",  required=True, help="Subject name e.g. 'History'")
    parser.add_argument("--chapter",  required=True, help="Chapter name (must match sheet exactly)")
    parser.add_argument("--no-api",   action="store_true", help="Skip Slides API, use PPTX download")
    parser.add_argument("--list-unmapped", action="store_true", help="List slides with no topic mapping")
    args = parser.parse_args()

    await connect_db()

    try:
        if args.list_unmapped:
            rows = await list_unmapped_slides(args.subject, args.chapter)
            if not rows:
                print("✓ All slides are mapped!")
            else:
                print(f"\n⚠ {len(rows)} unmapped slides:\n")
                for r in rows:
                    print(f"  Slide {r['slide_index']+1}: '{r['title'] or '(no title)'}' [{r['mapping_method']}]")
                    if r["body_text"]:
                        print(f"    Body: {r['body_text'][:80]}...")
        else:
            stats = await run_slides_ingest(
                subject=args.subject,
                chapter_name=args.chapter,
                use_api=not args.no_api,
            )
            print("\n── Summary ──────────────────────────────")
            for k, v in stats.items():
                print(f"  {k:20}: {v}")
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
