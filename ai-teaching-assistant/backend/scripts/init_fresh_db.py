"""
scripts/init_fresh_db.py
─────────────────────────
Fresh database initialisation for Visual Scrapbook v2.

WARNING: This script DROPS all existing tables and recreates them.
         Run only once at project setup, or to reset everything.

Usage:
    python -m scripts.init_fresh_db
    python -m scripts.init_fresh_db --drop-only   # just drop, don't recreate
"""

import asyncio
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../.env"))

from app.db.postgres import connect_db, close_db, drop_all, init_db


async def main(drop_only: bool = False) -> None:
    print("=" * 60)
    print("Visual Scrapbook v2 — Fresh DB Setup")
    print("=" * 60)

    await connect_db()

    print("\n[1/2] Dropping all existing tables...")
    await drop_all()

    if not drop_only:
        print("[2/2] Creating new schema...")
        await init_db()
        print("\n✓ Database ready with fresh v2 schema.")
        print("\nTables created:")
        tables = [
            "subjects", "chapters", "topics",
            "topic_aliases", "topic_lines", "topic_embeddings",
            "slides", "assets", "map_layers",
            "live_sessions", "transcript_logs", "feedback_logs",
            "eval_sets", "tuning_history",
        ]
        for t in tables:
            print(f"  • {t}")
    else:
        print("\n✓ All tables dropped. Run without --drop-only to recreate.")

    await close_db()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fresh DB setup for Visual Scrapbook v2")
    parser.add_argument("--drop-only", action="store_true", help="Only drop tables, do not recreate")
    args = parser.parse_args()
    asyncio.run(main(drop_only=args.drop_only))
