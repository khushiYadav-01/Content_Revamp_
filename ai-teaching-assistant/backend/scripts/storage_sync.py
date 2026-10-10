"""
scripts/storage_sync.py
────────────────────────
CLI runner for Stage 3d: Supabase Storage Upload.

Usage:
    # Upload pending assets for a chapter
    python -m scripts.storage_sync --subject History --chapter "Gandhian Era First Phase"

    # Upload approved assets only
    python -m scripts.storage_sync --subject History --chapter "Gandhian Era First Phase" --status approved

    # Upload all assets for all chapters in a subject
    python -m scripts.storage_sync --subject History --all-chapters
"""

import asyncio
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../.env"))

from app.db.postgres import connect_db, close_db
from app.prep.storage_sync import run_storage_sync, run_storage_sync_all


async def main() -> None:
    parser = argparse.ArgumentParser(description="Stage 3d: Supabase Storage Upload")
    parser.add_argument("--subject",      required=True, help="Subject name e.g. 'History'")
    parser.add_argument("--chapter",      help="Chapter name. Required unless --all-chapters.")
    parser.add_argument("--status",       default="pending",
                        choices=["pending", "approved", "all"],
                        help="Which assets to upload (default: pending)")
    parser.add_argument("--all-chapters", action="store_true",
                        help="Upload for all chapters in subject")
    args = parser.parse_args()

    if not args.all_chapters and not args.chapter:
        parser.error("--chapter is required unless --all-chapters is specified")

    await connect_db()

    try:
        if args.all_chapters:
            stats = await run_storage_sync_all(args.subject)
        else:
            stats = await run_storage_sync(
                subject=args.subject,
                chapter_name=args.chapter,
                status_filter=args.status,
            )
        print("\n── Summary ──────────────────────────────")
        for k, v in stats.items():
            print(f"  {k:10}: {v}")
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
