"""
diag_errors.py
Runs ingest pipeline on ONE public chapter, captures full traceback.
Also prints first 3 errors from each category so we know exact failure.
"""
import sys, os, traceback, asyncio
sys.path.insert(0, ".")
from dotenv import load_dotenv; load_dotenv()

from app.sheets.reader     import read_master_sheet, read_sub_sheet
from app.sheets.downloader import download_pptx, is_publicly_accessible
from scripts.run_prep_pipeline import run_prep

MASTER_SHEET_ID = os.getenv("MASTER_SHEET_ID", "1B4eGciF_P5WKMv9m4dKQYxCRPW4WSx3QrVSOebYkBHg")

print("Reading master sheet...")
entries = read_master_sheet(MASTER_SHEET_ID)
print(f"{len(entries)} entries\n")

# Collect the first 3 public chapters across all subjects
public_chapters = []
for entry in entries:
    subject = entry["subject"]
    sub_id  = entry.get("sub_sheet_id")
    if not sub_id:
        continue
    try:
        rows = read_sub_sheet(subject, sub_id, entry.get("gid"))
    except Exception as e:
        print(f"  sub-sheet read error for '{subject}': {e}")
        continue
    for ch in rows:
        ok, reason = is_publicly_accessible(ch.ppt_url)
        if ok:
            public_chapters.append(ch)
        if len(public_chapters) >= 3:
            break
    if len(public_chapters) >= 3:
        break

print(f"\nFirst {len(public_chapters)} public chapter(s) found:")
for ch in public_chapters:
    print(f"  subject={ch.subject!r}  chapter={ch.chapter!r}")
    print(f"  url    ={ch.ppt_url[:80]}")

print("\n" + "="*60)
print("Running full pipeline on first public chapter...")
print("="*60)

if not public_chapters:
    print("No public chapters found — all files are private.")
    sys.exit(0)

ch = public_chapters[0]
try:
    local_path = download_pptx(ch.ppt_url, ch.subject, ch.chapter)
    print(f"Downloaded: {local_path}")
    asyncio.run(run_prep(local_path, ch.subject))
    print("\n✅ PIPELINE SUCCEEDED")
except Exception as e:
    print(f"\n❌ PIPELINE FAILED: {type(e).__name__}: {e}")
    traceback.print_exc()
