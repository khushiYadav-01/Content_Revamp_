"""Quick probe: Master Sheet → History sub-sheet → History PPT links"""
import sys, os
sys.path.insert(0, ".")
from dotenv import load_dotenv; load_dotenv()

from app.sheets.reader import read_master_sheet, read_sub_sheet, _get_service_email
from googleapiclient.errors import HttpError

MASTER_SHEET_ID = os.getenv("MASTER_SHEET_ID", "1B4eGciF_P5WKMv9m4dKQYxCRPW4WSx3QrVSOebYkBHg")
KEY_PATH        = os.getenv("GOOGLE_SERVICE_ACCOUNT_KEY_PATH", "credentials/service-account-key.json")

print(f"\nService account: {_get_service_email()}")
print(f"Master Sheet   : {MASTER_SHEET_ID}\n")

# ── Step 1: Read master sheet ─────────────────────────────────────────────────
print("=== Step 1: Master Sheet entries ===")
try:
    entries = read_master_sheet(MASTER_SHEET_ID)
except Exception as e:
    print(f"FAILED reading master sheet: {type(e).__name__}: {e}")
    sys.exit(1)

print(f"\nTotal entries found: {len(entries)}")
for e in entries:
    kind = "DIRECT_PPT" if e.get("direct_ppt") else "SUB_SHEET"
    val  = e.get("direct_ppt") or e.get("sub_sheet_id", "N/A")
    print(f"  {kind}  subject={e['subject']!r:20s}  id/url={val[:50]}")

# ── Step 2: Find History entry specifically ───────────────────────────────────
print("\n=== Step 2: Finding History entry ===")
history_entries = [e for e in entries if "gs" in e["subject"].lower() or
                   "history" in e["subject"].lower()]
print(f"Entries that match History/GS: {len(history_entries)}")
for e in history_entries:
    print(f"  subject={e['subject']!r}  sub_sheet_id={e.get('sub_sheet_id')}")

# Try every GS/GA entry and read its sub-sheet
print("\n=== Step 3: Reading each sub-sheet ===")
for entry in entries:
    subject = entry["subject"]
    sub_id  = entry.get("sub_sheet_id")
    if not sub_id:
        print(f"  [SKIP direct PPT] '{subject}'")
        continue
    print(f"\n  Subject: '{subject}'  sub_sheet_id: {sub_id}")
    try:
        rows = read_sub_sheet(subject, sub_id, entry.get("gid"))
        print(f"  → {len(rows)} chapter(s) with PPT links")
        for r in rows[:3]:
            print(f"     chapter={r.chapter!r:40s}  url={r.ppt_url[:60]}")
        if len(rows) > 3:
            print(f"     ... and {len(rows)-3} more")
    except PermissionError as e:
        print(f"  ✗ 403 PERMISSION DENIED — {e}")
    except HttpError as e:
        print(f"  ✗ HTTP {e.status_code}: {e.reason}")
    except Exception as e:
        print(f"  ✗ {type(e).__name__}: {e}")

print("\n=== Done ===\n")
