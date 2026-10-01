"""
run_history.py
──────────────
Targeted pipeline: GS/GA → History ONLY.

Why a separate script?
  All GS/GA sub-topics (History, Polity, Geography, Economy, Science…) share
  the same subject string "GS/GA" in the Master Sheet column C.  The standard
  --subjects filter cannot distinguish them; it would process all nine.
  This script targets the History sub-sheet directly by its known spreadsheet
  ID and stores every concept under subject = "History" so it is correctly
  tagged and searchable during live class.

History sub-sheet ID  : 1KvwcHJVBmqGzPxsjSQQNhdo-1w-mtKVI1mJ8Q92eI3w
  (confirmed from Master Sheet probe — tab "HistoryPPT")

Flow per chapter:
  1.  Read History sub-sheet → list of (chapter, ppt_url)
  2.  Accessibility check   → skip private files
  3.  Download .pptx        → backend/downloads/  (cached)
  4.  run_prep()            → extract text → LLM → embed → ChromaDB + Postgres
  5.  Report results

Run:
    cd backend
    python run_history.py

    # Dry-run (no download / no prep):
    python run_history.py --dry-run
"""

import sys, os, asyncio, time, traceback, argparse
sys.path.insert(0, ".")
from dotenv import load_dotenv
load_dotenv()

from app.sheets.reader     import read_sub_sheet
from app.sheets.downloader import download_pptx, is_publicly_accessible
from scripts.run_prep_pipeline import run_prep

# ── Known History sub-sheet (confirmed from Master Sheet probe) ───────────────
HISTORY_SHEET_ID = "1KvwcHJVBmqGzPxsjSQQNhdo-1w-mtKVI1mJ8Q92eI3w"
SUBJECT_LABEL    = "History"          # stored in ChromaDB and Postgres

# ── CLI ───────────────────────────────────────────────────────────────────────
p = argparse.ArgumentParser(description="Run prep pipeline for History only.")
p.add_argument("--dry-run", "-n", action="store_true",
               help="List chapters without downloading or processing")
p.add_argument("--force-redownload", action="store_true",
               help="Re-download even if already cached")
args = p.parse_args()

DRY_RUN          = args.dry_run
FORCE_REDOWNLOAD = args.force_redownload

print("\n" + "="*64)
print("  History Pipeline  —  GS/GA → History")
print(f"  Sub-sheet ID : {HISTORY_SHEET_ID}")
print(f"  Subject tag  : {SUBJECT_LABEL}")
print(f"  Dry run      : {DRY_RUN}")
print("="*64 + "\n")

# ── Step 1: Read History sub-sheet ────────────────────────────────────────────
print("Step 1 — Reading History sub-sheet …")
try:
    chapters = read_sub_sheet(SUBJECT_LABEL, HISTORY_SHEET_ID)
except PermissionError as e:
    print(f"  ✗  Permission denied: {e}")
    sys.exit(1)
except Exception as e:
    print(f"  ✗  {type(e).__name__}: {e}")
    traceback.print_exc()
    sys.exit(1)

print(f"  → {len(chapters)} chapter(s) found\n")
for ch in chapters:
    print(f"     • {ch.chapter}")

# ── Step 2: Accessibility check ───────────────────────────────────────────────
print(f"\nStep 2 — Checking which PPTs are publicly accessible …")
public, private = [], []
for ch in chapters:
    ok, reason = is_publicly_accessible(ch.ppt_url)
    if ok:
        public.append(ch)
        print(f"  ✓  PUBLIC   {ch.chapter}")
    else:
        private.append(ch)
        print(f"  ✗  PRIVATE  {ch.chapter}  ({reason})")

print(f"\n  Public : {len(public)}  |  Private (will skip): {len(private)}")

if DRY_RUN:
    print("\n[DRY RUN — stopping here. Remove --dry-run to process.]\n")
    sys.exit(0)

if not public:
    print("\n  No public chapters to process. "
          "Ask the content team to set 'Anyone with the link → Viewer' "
          "on the History PPTs.")
    sys.exit(0)

# ── Steps 3-5: Download → Prep pipeline ─────────────────────────────────────
print(f"\nSteps 3–5 — Download + Prep pipeline …\n")

results = []
total_concepts = 0

for idx, ch in enumerate(public, 1):
    print(f"{'─'*60}")
    print(f"  [{idx}/{len(public)}]  {ch.chapter}")

    # ── Download ──────────────────────────────────────────────────────────────
    t0 = time.time()
    try:
        local_path = download_pptx(
            ppt_url=ch.ppt_url,
            subject=SUBJECT_LABEL,
            chapter=ch.chapter,
            force=FORCE_REDOWNLOAD,
        )
        print(f"  Downloaded : {os.path.basename(local_path)}")
    except Exception as exc:
        elapsed = time.time() - t0
        print(f"  ✗  DOWNLOAD FAILED ({elapsed:.1f}s): {exc}")
        results.append({"chapter": ch.chapter, "status": "DOWNLOAD_FAIL",
                        "elapsed": elapsed, "concepts": 0, "error": str(exc)})
        continue

    # ── Prep pipeline ─────────────────────────────────────────────────────────
    try:
        asyncio.run(run_prep(local_path, SUBJECT_LABEL))
        elapsed = time.time() - t0
        # Count concepts that were saved (captured via stdout above —
        # we parse them from the print output is fragile; count from DB instead)
        results.append({"chapter": ch.chapter, "status": "OK",
                        "elapsed": elapsed, "concepts": None, "error": None})
        print(f"  ✓  Completed in {elapsed:.1f}s\n")
    except Exception as exc:
        elapsed = time.time() - t0
        err_str = f"{type(exc).__name__}: {exc}"
        print(f"  ✗  PREP FAILED ({elapsed:.1f}s): {err_str}")
        traceback.print_exc()
        results.append({"chapter": ch.chapter, "status": "PREP_FAIL",
                        "elapsed": elapsed, "concepts": 0, "error": err_str})

# ── Summary ───────────────────────────────────────────────────────────────────
ok_count   = sum(1 for r in results if r["status"] == "OK")
fail_count = sum(1 for r in results if r["status"] != "OK")

print("="*64)
print("  HISTORY PIPELINE — FINAL REPORT")
print("="*64)
print(f"  {'#':<4}  {'Status':<15}  {'Time':>6}  Chapter")
print(f"  {'─'*4}  {'─'*15}  {'─'*6}  {'─'*38}")
for i, r in enumerate(results, 1):
    sym = "✓" if r["status"] == "OK" else "✗"
    print(f"  {i:<4}  {sym} {r['status']:<14}  {r['elapsed']:>5.1f}s  {r['chapter'][:38]}")
    if r["error"]:
        print(f"         Error: {r['error'][:80]}")

print()
print(f"  Chapters attempted  : {len(results)}")
print(f"  Skipped (private)   : {len(private)}")
print(f"  ✓ Succeeded         : {ok_count}")
print(f"  ✗ Failed            : {fail_count}")
print("="*64 + "\n")
