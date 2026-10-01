"""
scripts/ingest_from_sheets.py
──────────────────────────────
Full orchestrator: Google Sheets  →  PPT download  →  Prep pipeline.

Flow
────
1. Read Master Sheet  → list of (subject, sub-sheet URL)
2. For each subject, read its Sub-Sheet  → list of (chapter, PPT URL)
3. For each chapter, download the .pptx from its public Google export URL
4. Pass the .pptx to run_prep()  (text extraction → LLM → embed → DBs)

Connects to the existing prep pipeline (Section 5, master-build-spec) via
the same run_prep() function used by the CLI.

Usage
─────
  cd backend

  # Process every subject in the Master Sheet
  python -m scripts.ingest_from_sheets

  # Limit to specific subjects (comma-separated, case-insensitive)
  python -m scripts.ingest_from_sheets --subjects "History,Geography"

  # Dry run — read sheets and list what would be processed, no download/prep
  python -m scripts.ingest_from_sheets --dry-run

  # Re-download even cached files
  python -m scripts.ingest_from_sheets --force-redownload

Environment variables (all in backend/.env)
─────────────────────────────────────────────
  GOOGLE_SERVICE_ACCOUNT_KEY_PATH   path to service-account-key.json
  MASTER_SHEET_ID                   Google Sheets ID of the Master Sheet
  PPT_DOWNLOAD_DIR                  local cache dir (default: ./downloads)
  FORCE_REDOWNLOAD                  set to "true" to bypass cache
"""

import sys
import os
import asyncio
import argparse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
load_dotenv()

from app.sheets.reader     import read_master_sheet, read_sub_sheet
from app.sheets.downloader import download_pptx, is_publicly_accessible
from scripts.run_prep_pipeline import run_prep

MASTER_SHEET_ID = os.getenv(
    "MASTER_SHEET_ID",
    "1B4eGciF_P5WKMv9m4dKQYxCRPW4WSx3QrVSOebYkBHg",
)


# ── CLI args ──────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Ingest PPTs from Google Sheets into the AI Teaching Assistant."
    )
    p.add_argument(
        "--subjects", "-s",
        default="",
        help="Comma-separated subject names to process (default: all)",
    )
    p.add_argument(
        "--dry-run", "-n",
        action="store_true",
        help="Read sheets and print what would be processed — no download or prep",
    )
    p.add_argument(
        "--force-redownload",
        action="store_true",
        help="Re-download PPTs even if already cached locally",
    )
    p.add_argument(
        "--master-sheet-id",
        default=MASTER_SHEET_ID,
        help="Override the Master Sheet ID",
    )
    return p.parse_args()


# ── Main orchestrator ─────────────────────────────────────────────────────────

async def ingest(
    master_sheet_id: str,
    subject_filter:  set[str],
    dry_run:         bool,
    force_redownload: bool,
) -> None:
    """Full pipeline: sheets → download → prep."""

    print(f"\n{'='*64}")
    print(f"  AI Teaching Assistant — Google Sheets Ingestion")
    print(f"  Master Sheet ID : {master_sheet_id}")
    print(f"  Subject filter  : {subject_filter or 'ALL'}")
    print(f"  Dry run         : {dry_run}")
    print(f"{'='*64}\n")

    # ── Step 1: Read Master Sheet ─────────────────────────────────────────────
    print("Step 1 — Reading Master Sheet ...")
    subject_entries = read_master_sheet(master_sheet_id)
    print(f"  → {len(subject_entries)} subject(s) found\n")

    if not subject_entries:
        print("No subjects found. Check the Master Sheet ID and service account access.")
        return

    # ── Step 2: Filter subjects ───────────────────────────────────────────────
    if subject_filter:
        subject_entries = [
            e for e in subject_entries
            if e["subject"].lower() in {s.lower() for s in subject_filter}
        ]
        print(f"  After filter: {len(subject_entries)} subject(s)\n")

    # ── Step 3: Walk each subject's sub-sheet ─────────────────────────────────
    total_ok    = 0
    total_skip  = 0
    total_error = 0

    for entry in subject_entries:
        subject      = entry["subject"]
        sub_sheet_id = entry.get("sub_sheet_id")
        gid          = entry.get("gid")
        direct_ppt   = entry.get("direct_ppt")

        print(f"\n{'─'*60}")
        print(f"  Subject: {subject}")
        print(f"{'─'*60}")

        # ── Handle direct PPT entries (no sub-sheet) ──────────────────────────
        if direct_ppt:
            from app.sheets.reader import SubSheetRow
            chapters = [SubSheetRow(subject=subject, chapter=subject,
                                    ppt_url=direct_ppt, sub_sheet_id="master")]
        elif not sub_sheet_id:
            print(f"  SKIP — no sub_sheet_id")
            total_skip += 1
            continue
        else:
            try:
                chapters = read_sub_sheet(subject, sub_sheet_id, gid)
            except Exception as exc:
                print(f"  ERROR reading sub-sheet: {exc}")
                total_error += 1
                continue

        print(f"  → {len(chapters)} chapter(s) with PPT links\n")

        for ch in chapters:
            chapter = ch.chapter
            ppt_url = ch.ppt_url

            print(f"  Chapter: {chapter}")
            print(f"  URL    : {ppt_url}")

            if dry_run:
                # In dry-run, also check if the file is publicly accessible
                accessible, reason = is_publicly_accessible(ppt_url)
                status = "✓ PUBLIC" if accessible else f"✗ PRIVATE ({reason})"
                print(f"  [DRY RUN] {status}\n")
                if accessible:
                    total_ok += 1
                else:
                    total_skip += 1
                continue

            # ── Step 4a: Pre-flight accessibility check ───────────────────────
            accessible, reason = is_publicly_accessible(ppt_url)
            if not accessible:
                print(f"  SKIP (private file): {reason}\n")
                total_skip += 1
                continue

            # ── Step 4a: Download PPT ────────────────────────────────────────
            try:
                local_path = download_pptx(
                    ppt_url=ppt_url,
                    subject=subject,
                    chapter=chapter,
                    force=force_redownload,
                )
            except Exception as exc:
                print(f"  DOWNLOAD ERROR: {exc}\n")
                total_error += 1
                continue

            # ── Step 4b: Run prep pipeline ───────────────────────────────────
            try:
                await run_prep(local_path, subject)
                total_ok += 1
            except Exception as exc:
                print(f"  PREP ERROR for '{chapter}': {exc}\n")
                total_error += 1

    # ── Summary ───────────────────────────────────────────────────────────────
    print(f"\n{'='*64}")
    print(f"  Ingestion {'(DRY RUN) ' if dry_run else ''}complete")
    print(f"  ✓ OK       : {total_ok}")
    print(f"  ✗ Errors   : {total_error}")
    print(f"  ⊘ Skipped  : {total_skip}  (private/inaccessible files)")
    print(f"{'='*64}\n")


# ── Entrypoint ────────────────────────────────────────────────────────────────

def main() -> None:
    args = parse_args()

    subject_filter: set[str] = set()
    if args.subjects:
        subject_filter = {s.strip() for s in args.subjects.split(",") if s.strip()}

    if args.force_redownload:
        os.environ["FORCE_REDOWNLOAD"] = "true"

    asyncio.run(ingest(
        master_sheet_id  = args.master_sheet_id,
        subject_filter   = subject_filter,
        dry_run          = args.dry_run,
        force_redownload = args.force_redownload,
    ))


if __name__ == "__main__":
    main()
