"""
scripts/enrichment.py
──────────────────────
CLI runner for Stage 3a: Topic Enrichment.

Usage:
    # Enrich all topics in a chapter
    python -m scripts.enrichment --subject History --chapter "Gandhian Era First Phase"

    # Re-generate even if already enriched
    python -m scripts.enrichment --subject History --chapter "Gandhian Era First Phase" --overwrite

    # Show enrichment status without running
    python -m scripts.enrichment --subject History --chapter "Gandhian Era First Phase" --status
"""

import asyncio
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../.env"))

from app.db.postgres import connect_db, close_db
from app.prep.enrichment import run_enrichment, get_enrichment_summary


async def main() -> None:
    parser = argparse.ArgumentParser(description="Stage 3a: Topic Enrichment via Gemini")
    parser.add_argument("--subject",   required=True, help="Subject name e.g. 'History'")
    parser.add_argument("--chapter",   required=True, help="Chapter name (must match sheet exactly)")
    parser.add_argument("--overwrite", action="store_true", help="Re-generate even if already enriched")
    parser.add_argument("--status",    action="store_true", help="Show enrichment status, don't run")
    args = parser.parse_args()

    await connect_db()

    try:
        if args.status:
            rows = await get_enrichment_summary(args.subject, args.chapter)
            print(f"\n── Enrichment Status: {args.subject} / {args.chapter} ──")
            print(f"{'#':<4} {'Topic':<45} {'Type':<10} {'Aliases':<8} {'Lines':<6} {'Queries'}")
            print("-" * 85)
            for i, r in enumerate(rows, 1):
                queries = len(r["search_queries"]) if r["search_queries"] else 0
                status  = "✓" if r["alias_count"] > 0 else "✗"
                print(
                    f"{status}{i:<3} {r['topic_text'][:44]:<45} "
                    f"{(r['visual_type'] or '—'):<10} "
                    f"{r['alias_count']:<8} {r['line_count']:<6} {queries}"
                )
            total    = len(rows)
            enriched = sum(1 for r in rows if r["alias_count"] > 0)
            print(f"\n  {enriched}/{total} topics enriched")
        else:
            stats = await run_enrichment(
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
