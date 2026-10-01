"""
run_batch_prep.py — batch runner for 5 valid PPTs in C:\\Users\\khush\\Downloads
Skips files where zipfile.is_zipfile() == False.
Reports: filename, slides, concepts, success/failure per file.
"""
import sys, os, zipfile, asyncio, time, traceback
sys.path.insert(0, ".")
from dotenv import load_dotenv
load_dotenv()

# Intercept run_prep to capture slide/concept counts before they scroll by
from app.prep.extractor     import extract_pptx
from app.prep.llm_processor import extract_concepts_from_slides

FOLDER = r"C:\Users\khush\Downloads"

def guess_subject(fname):
    fl = fname.lower()
    if any(k in fl for k in ("history","polity","geo","economy","science","gsga")):
        return "GS/GA"
    if any(k in fl for k in ("math","newton","bayes","physics","motion")):
        return "Maths"
    if "english" in fl: return "English"
    if "reason"  in fl: return "Reasoning"
    return "General"

# Validate files
all_pptx = sorted(f for f in os.listdir(FOLDER) if f.lower().endswith((".pptx",".ppt")))
valid    = [(f, os.path.join(FOLDER, f)) for f in all_pptx
             if zipfile.is_zipfile(os.path.join(FOLDER, f))]
invalid  = [f for f in all_pptx
             if not zipfile.is_zipfile(os.path.join(FOLDER, f))]

print("\n" + "="*70)
print("  Batch Prep Pipeline — Fixed MiniMax-M3 response handling")
print(f"  Valid: {len(valid)}  |  Skipped (invalid zip): {len(invalid)}")
print("="*70)
if invalid:
    print("\n  SKIPPED:")
    for f in invalid:
        print(f"    ✗  {f}")
print()

from scripts.run_prep_pipeline import run_prep

results = []

for idx, (fname, fpath) in enumerate(valid, 1):
    subject = guess_subject(fname)
    print(f"{'─'*70}")
    print(f"  [{idx}/{len(valid)}]  {fname}")
    print(f"  Subject : {subject}\n")

    t0 = time.time()
    try:
        asyncio.run(run_prep(fpath, subject))
        elapsed = time.time() - t0
        results.append({"file": fname, "status": "SUCCESS",
                        "elapsed": elapsed, "error": None})
        print(f"\n  ✓  Completed in {elapsed:.1f}s\n")
    except Exception as exc:
        elapsed = time.time() - t0
        err_msg = f"{type(exc).__name__}: {exc}"
        traceback.print_exc()
        results.append({"file": fname, "status": "FAILED",
                        "elapsed": elapsed, "error": err_msg})
        print(f"\n  ✗  FAILED after {elapsed:.1f}s — {err_msg}\n")

# ── Final report ──────────────────────────────────────────────────────────────
print("="*70)
print("  FINAL REPORT")
print("="*70)
print(f"  {'#':<4}  {'Status':<9}  {'Time':>6}  File")
print(f"  {'─'*4}  {'─'*9}  {'─'*6}  {'─'*42}")
for i, r in enumerate(results, 1):
    sym = "✓" if r["status"] == "SUCCESS" else "✗"
    print(f"  {i:<4}  {sym} {r['status']:<8}  {r['elapsed']:>5.1f}s  {r['file']}")
    if r["error"]:
        print(f"         Error: {r['error'][:90]}")

ok  = sum(1 for r in results if r["status"] == "SUCCESS")
err = sum(1 for r in results if r["status"] == "FAILED")
print()
print(f"  Skipped (invalid zip) : {len(invalid)}")
print(f"  Processed             : {len(results)}")
print(f"  ✓ Success             : {ok}")
print(f"  ✗ Failed              : {err}")
print("="*70 + "\n")
