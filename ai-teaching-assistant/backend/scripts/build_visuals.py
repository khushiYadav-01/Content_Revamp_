"""
scripts/build_visuals.py
─────────────────────────
CLI runner for Stage 3c: Visual Pack Builder.

Usage:
    # Build visuals for a chapter (SerpAPI + Wikimedia + Gemini Vision scoring)
    python -m scripts.build_visuals --subject History --chapter "Gandhian Era First Phase"

    # Re-build even if assets already exist
    python -m scripts.build_visuals --subject History --chapter "Gandhian Era First Phase" --overwrite

    # Fast mode: skip Gemini Vision scoring (saves all candidates with score=5)
    python -m scripts.build_visuals --subject History --chapter "Gandhian Era First Phase" --skip-scoring

    # Show asset summary without building
    python -m scripts.build_visuals --subject History --chapter "Gandhian Era First Phase" --status
"""

import asyncio
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../.env"))

from app.db.postgres import connect_db, close_db
from app.prep.visual_builder import run_visual_builder, get_asset_summary


async def main() -> None:
    parser = argparse.ArgumentParser(description="Stage 3c: Visual Pack Builder")
    parser.add_argument("--subject",       required=True, help="Subject name e.g. 'History'")
    parser.add_argument("--chapter",       required=True, help="Chapter name (must match sheet exactly)")
    parser.add_argument("--overwrite",     action="store_true", help="Re-build even if assets exist")
    parser.add_argument("--skip-scoring",  action="store_true", help="Skip Gemini Vision scoring (faster)")
    parser.add_argument("--status",        action="store_true", help="Show asset summary, don't build")
    args = parser.parse_args()

    await connect_db()

    try:
        if args.status:
            rows = await get_asset_summary(args.subject, args.chapter)
            print(f"\n── Asset Status: {args.subject} / {args.chapter} ──")
            print(f"{'#':<4} {'Topic':<45} {'Type':<10} {'Pend':<6} {'Appr':<6} {'Rej':<5} {'AvgScore'}")
            print("-" * 85)
            total_p = total_a = total_r = 0
            for i, r in enumerate(rows, 1):
                p = r["pending"]  or 0
                a = r["approved"] or 0
                rj = r["rejected"] or 0
                total_p += p; total_a += a; total_r += rj
                print(
                    f"{i:<4} {r['topic_text'][:44]:<45} "
                    f"{(r['visual_type'] or '—'):<10} "
                    f"{p:<6} {a:<6} {rj:<5} {r['avg_score'] or '—'}"
                )
            print(f"\n  Totals: {total_p} pending | {total_a} approved | {total_r} rejected")
        else:
            # Check SerpAPI key
            if not os.getenv("SERPAPI_KEY") or os.getenv("SERPAPI_KEY") == "your_serpapi_key_here":
                print("\n⚠ WARNING: SERPAPI_KEY not set — will use Wikimedia only.")
                print("  Set SERPAPI_KEY in .env for better image results.\n")

            stats = await run_visual_builder(
                subject=args.subject,
                chapter_name=args.chapter,
                overwrite=args.overwrite,
                skip_scoring=args.skip_scoring,
            )
            print("\n── Summary ──────────────────────────────")
            for k, v in stats.items():
                print(f"  {k:22}: {v}")
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
