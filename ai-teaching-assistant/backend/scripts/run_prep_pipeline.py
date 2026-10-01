"""
scripts/run_prep_pipeline.py
─────────────────────────────
Offline Prep Pipeline — Step 3 (Section 5.3).

Wires together ALL prep components in order:
    1. Extract text from PPT/PDF
    2. LLM concept breakdown (GPT-4o)
    3. Embed each concept (summary + trigger phrases)
    4. Save embedding to ChromaDB (vector_store)
    5. Save metadata to Postgres (concepts + assets tables)
    6. Fetch real assets (images/maps/facts) via content-sourcing APIs

Usage:
    cd backend
    python -m scripts.run_prep_pipeline \
        --file path/to/lecture.pptx \
        --subject "History"

    # Or from Python:
    from scripts.run_prep_pipeline import run_prep
    import asyncio
    asyncio.run(run_prep("lecture.pptx", "History"))
"""

import sys
import os
import asyncio
import argparse

# Allow running as  python -m scripts.run_prep_pipeline  from backend/
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.prep.extractor        import extract_pptx, extract_file
from app.prep.llm_processor    import extract_concepts, extract_concepts_from_slides
from app.prep.embedder         import embed_concept
from app.db.vector_store       import add_concept
from app.db.postgres           import db, connect_db, close_db, get_or_create_subject
from app.sourcing.content_fetcher import fetch_assets_for_concept


async def run_prep(file_path: str, subject: str) -> None:
    """
    Full offline prep pipeline for one file + subject.

    Parameters
    ----------
    file_path : Absolute or relative path to .pptx / .pdf / .txt file
    subject   : Subject name (e.g. "History", "Geography")
    """
    await connect_db()

    try:
        print(f"\n{'='*60}")
        print(f"  AI Teaching Assistant — Offline Prep Pipeline")
        print(f"  File   : {file_path}")
        print(f"  Subject: {subject}")
        print(f"{'='*60}\n")

        # ── Step 1: Text Extraction ───────────────────────────────────────────
        print("Step 1 / 5 — Extracting text ...")
        ext = os.path.splitext(file_path)[1].lower()
        if ext in (".pptx", ".ppt"):
            slides = extract_pptx(file_path)
            print(f"  → {len(slides)} slides extracted.")
            concepts_raw = extract_concepts_from_slides(slides, subject)
        else:
            raw_text = extract_file(file_path)
            print(f"  → {len(raw_text.split())} words extracted.")
            concepts_raw = extract_concepts(raw_text, subject)

        print(f"  → {len(concepts_raw)} concepts identified by LLM.\n")

        # ── Step 2: Ensure subject exists in Postgres ─────────────────────────
        print("Step 2 / 5 — Resolving subject in Postgres ...")
        subject_id = await get_or_create_subject(subject)
        print(f"  → subject_id = {subject_id}\n")

        # ── Steps 3-5: Embed → ChromaDB → Postgres → Assets ──────────────────
        print("Steps 3-5 / 5 — Embedding, storing, and fetching assets ...")
        for idx, concept in enumerate(concepts_raw, start=1):
            title = concept.get("title", f"Concept {idx}")
            print(f"  [{idx:>3}/{len(concepts_raw)}] {title}")

            # 3. Generate embedding
            embedding = embed_concept(concept)

            # 4. Save to ChromaDB (returns concept_id UUID)
            concept_id = add_concept(concept, embedding)
            print(f"         → concept_id: {concept_id} (saved to ChromaDB)")

            # 5a. Save metadata to Postgres concepts table
            await db.execute(
                """
                INSERT INTO concepts
                    (id, title, subject_id, summary,
                     relatable_example, interesting_fact, visual_type)
                VALUES
                    (:id, :title, :subject_id, :summary,
                     :relatable_example, :interesting_fact, :visual_type)
                ON CONFLICT (id) DO NOTHING
                """,
                {
                    "id":                concept_id,
                    "title":             str(concept.get("title", "")),
                    "subject_id":        subject_id,
                    "summary":           str(concept.get("summary", "")),
                    "relatable_example": str(concept.get("relatable_example", "")),
                    "interesting_fact":  str(concept.get("interesting_fact", "")),
                    "visual_type":       ",".join(concept.get("visual_type", [])),
                },
            )

            # 5b. Fetch assets via content-sourcing APIs (no manual scraping)
            visual_query = concept.get("visual_query", concept.get("title", ""))
            visual_types = concept.get("visual_type", [])
            assets = fetch_assets_for_concept(visual_query, visual_types)
            print(f"         → {len(assets)} asset(s) fetched from APIs")

            for asset in assets:
                # ── Normalize every asset field — defensive, handles all types ─
                def _to_str(v, default="") -> str:
                    """Convert any value to a plain string safely."""
                    if v is None:           return default
                    if isinstance(v, str):  return v
                    if isinstance(v, dict):
                        # Try common string-valued keys first
                        for k in ("url", "uri", "regular", "source", "name", "text"):
                            if k in v and isinstance(v[k], str):
                                return v[k]
                        return default   # discard — don't store raw dicts as strings
                    return str(v)

                raw_url  = asset.get("url")
                raw_type = asset.get("type",   "image")
                raw_src  = asset.get("source", "")
                raw_cfg  = asset.get("display_config")

                # url: coerce to str or None (maps legitimately have url=None)
                if isinstance(raw_url, dict):
                    raw_url = (raw_url.get("regular") or raw_url.get("url")
                               or raw_url.get("uri")  or None)
                elif raw_url is not None:
                    raw_url = str(raw_url)

                # type / source: must be plain strings
                raw_type = _to_str(raw_type, "image")
                raw_src  = _to_str(raw_src,  "unknown")

                # display_config: serialize to JSON string for asyncpg JSONB
                import json as _json
                raw_cfg_json = _json.dumps(raw_cfg) if raw_cfg else "{}"

                await db.execute(
                    """
                    INSERT INTO assets
                        (concept_id, asset_type, asset_url, source, display_config)
                    VALUES
                        (:concept_id, :asset_type, :asset_url, :source, cast(:display_config as jsonb))
                    """,
                    {
                        "concept_id":     concept_id,
                        "asset_type":     raw_type,
                        "asset_url":      raw_url,
                        "source":         raw_src,
                        "display_config": raw_cfg_json,
                    },
                )

        print(f"\n✓  Prep pipeline complete — {len(concepts_raw)} concepts ready.\n")

    finally:
        await close_db()


# ── CLI entrypoint ────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the AI Teaching Assistant offline prep pipeline."
    )
    parser.add_argument(
        "--file", "-f", required=True,
        help="Path to the source file (.pptx, .pdf, or .txt)"
    )
    parser.add_argument(
        "--subject", "-s", required=True,
        help="Subject name (e.g. 'History', 'Geography', 'Polity')"
    )
    args = parser.parse_args()

    if not os.path.exists(args.file):
        print(f"Error: file not found — {args.file}")
        sys.exit(1)

    asyncio.run(run_prep(args.file, args.subject))


if __name__ == "__main__":
    main()
