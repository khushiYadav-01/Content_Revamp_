"""
run_gandhi_era.py
─────────────────
Offline prep pipeline for ONE chapter only:
  Subject : History  (GS/GA → History Review sub-sheet)
  Chapter : Gandhina Era First Phase and The Revolutionary Stage
  PPT     : public Google Slides (confirmed accessible)

Runs: download → extract text → Gemini concept breakdown → embed → ChromaDB + Postgres
"""
import sys, os, asyncio, time, traceback
sys.path.insert(0, ".")
from dotenv import load_dotenv
load_dotenv()

from app.sheets.downloader import download_pptx
from scripts.run_prep_pipeline import run_prep

# ── Exact details confirmed by probe ──────────────────────────────────────────
CHAPTER  = "Gandhina Era First Phase and The Revolutionary Stage"
PPT_URL  = "https://docs.google.com/presentation/d/1mKhZoBHgXtG883e1X7sFlFfE3EdNcYB6eiS28FQ8_Ks/edit?usp=sharing"
SUBJECT  = "History"

print("\n" + "="*64)
print("  Prep Pipeline — Single Chapter")
print(f"  Subject : {SUBJECT}")
print(f"  Chapter : {CHAPTER}")
print("="*64 + "\n")

# ── Step 1: Download PPT ──────────────────────────────────────────────────────
print("Step 1 — Downloading PPT …")
t0 = time.time()
try:
    local_path = download_pptx(
        ppt_url=PPT_URL,
        subject=SUBJECT,
        chapter=CHAPTER,
        force=False,          # use cache if already downloaded
    )
    print(f"  ✓ {os.path.basename(local_path)}  ({os.path.getsize(local_path)//1024} KB)\n")
except Exception as exc:
    print(f"  ✗ Download failed: {exc}")
    traceback.print_exc()
    sys.exit(1)

# ── Step 2: Full prep pipeline ────────────────────────────────────────────────
print("Step 2 — Running prep pipeline (extract → LLM → embed → save) …\n")
try:
    asyncio.run(run_prep(local_path, SUBJECT))
    elapsed = time.time() - t0
    print(f"\n{'='*64}")
    print(f"  ✅  COMPLETED in {elapsed:.1f}s")
    print(f"  Chapter : {CHAPTER}")
    print(f"  Subject : {SUBJECT}")
    print(f"  Status  : Concepts saved to ChromaDB + Postgres")
    print(f"{'='*64}\n")
except Exception as exc:
    elapsed = time.time() - t0
    print(f"\n{'='*64}")
    print(f"  ✗  FAILED after {elapsed:.1f}s")
    print(f"  Error: {type(exc).__name__}: {exc}")
    print(f"{'='*64}")
    traceback.print_exc()
    sys.exit(1)
