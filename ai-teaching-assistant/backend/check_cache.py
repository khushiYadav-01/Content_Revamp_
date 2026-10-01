import sys, inspect
sys.path.insert(0, ".")
from dotenv import load_dotenv; load_dotenv()
import scripts.run_prep_pipeline as m
# Print the actual source file being used + the summary line
print("Source file:", inspect.getfile(m))
import inspect
src = inspect.getsource(m.run_prep)
# Find the summary line in the INSERT block
for i, line in enumerate(src.splitlines()):
    if "summary" in line and ("str(" in line or "concept.get" in line):
        print(f"  line {i}: {line.strip()}")
