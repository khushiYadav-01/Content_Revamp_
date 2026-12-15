"""
scripts/build_storyboard.py
────────────────────────────
CLI runner for Stage 3c: Storyboard builder.

Run it after build_visuals and the image review, so approved images can be
placed in the storyboard.

Usage:
    # Build storyboards for every topic in a chapter
    python -m scripts.build_storyboard --subject History --chapter "Gandhian Era First Phase"

    # Rebuild even if a storyboard exists (e.g. after approving new images)
    python -m scripts.build_storyboard --subject History --chapter "Gandhian Era First Phase" --overwrite

    # Show what each topic's storyboard contains, without running
    python -m scripts.build_storyboard --subject History --chapter "Gandhian Era First Phase" --status
"""

import asyncio
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../.env"))

from app.db.postgres import connect_db, close_db
from app.prep.storyboard import run_storyboard_builder, get_storyboard_summary


async def main() -> None:
    parser = argparse.ArgumentParser(description="Stage 3c: Storyboard builder via Gemini")
    parser.add_argument("--subject",   required=True, help="Subject name e.g. 'History'")
    parser.add_argument("--chapter",   required=True, help="Chapter name (must match sheet exactly)")
    parser.add_argument("--overwrite", action="store_true", help="Rebuild even if a storyboard exists")
    parser.add_argument("--status",    action="store_true", help="Show storyboard status, don't run")
    args = parser.parse_args()

    await connect_db()
    try:
        if args.status:
            rows = await get_storyboard_summary(args.subject, args.chapter)
            print(f"\n── Storyboard Status: {args.subject} / {args.chapter} ──")
            for i, r in enumerate(rows, 1):
                mark  = "✓" if r["beats"] else "✗"
                beats = " → ".join(r["beats"]) or "—"
                print(f"{mark} {i:<3} {r['topic_text'][:40]:<41} {beats}  "
                      f"({r['triggers']} triggers, {r['assets']} approved images)")
            done = sum(1 for r in rows if r["beats"])
            print(f"\n  {done}/{len(rows)} topics have a storyboard")
        else:
            stats = await run_storyboard_builder(args.subject, args.chapter, overwrite=args.overwrite)
            print("\n── Summary ──────────────────────────────")
            for k, v in stats.items():
                print(f"  {k:10}: {v}")
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
