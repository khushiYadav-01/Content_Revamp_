"""
scripts/sheet_sync.py
──────────────────────
CLI runner for Stage 1: Sheet Sync.

Usage:
    # Sync all subjects found in Topic List Sheet
    python -m scripts.sheet_sync

    # Sync only History tab
    python -m scripts.sheet_sync --subject History

    # Sync without fetching PPT URLs (faster, for testing hierarchy only)
    python -m scripts.sheet_sync --subject History --skip-ppt-urls

    # Only patch missing PPT URLs (after fixing master sheet access)
    python -m scripts.sheet_sync --patch-ppt-only
"""

import asyncio
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../.env"))

from app.db.postgres import connect_db, close_db
from app.prep.sheet_sync import run_sheet_sync, patch_ppt_urls


async def main() -> None:
    parser = argparse.ArgumentParser(description="Stage 1: Sheet Sync")
    parser.add_argument(
        "--subject",
        type=str,
        default=None,
        help="Subject tab to sync (e.g. 'History'). Omit for all subjects.",
    )
    parser.add_argument(
        "--skip-ppt-urls",
        action="store_true",
        help="Skip master sheet PPT URL lookup (faster for testing hierarchy only).",
    )
    parser.add_argument(
        "--patch-ppt-only",
        action="store_true",
        help="Only update chapters with missing PPT URLs, don't re-sync hierarchy.",
    )
    args = parser.parse_args()

    await connect_db()

    try:
        if args.patch_ppt_only:
            await patch_ppt_urls()
        else:
            stats = await run_sheet_sync(
                subject=args.subject,
                skip_ppt_urls=args.skip_ppt_urls,
            )
            print("\n── Summary ──────────────────────────────")
            for k, v in stats.items():
                print(f"  {k:15}: {v}")
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
