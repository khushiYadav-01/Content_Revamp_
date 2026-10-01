"""
scripts/weekly_feedback_review.py
───────────────────────────────────
Feedback Loop — weekly batch job (Section 9).

What it does
────────────
1. Fetches all unreviewed wrong-match feedback_logs from Postgres
2. For each wrong match, asks GPT-4o to suggest 3-5 improved trigger phrases
   for the CORRECT concept (based on what the teacher actually said)
3. Embeds each new phrase and re-adds it to ChromaDB under the correct concept
4. Marks the feedback_log row as reviewed = true

Run weekly via cron or manually:
    cd backend
    python -m scripts.weekly_feedback_review

Schedule example (Linux cron — every Sunday 02:00):
    0 2 * * 0 cd /app/backend && python -m scripts.weekly_feedback_review >> /var/log/weekly_review.log 2>&1
"""

import sys
import os
import asyncio
import json
import re

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.llm_client     import gemini_model, GEMINI_MODEL
from app.db.postgres    import db, connect_db, close_db
from app.db.vector_store import add_concept
from app.prep.embedder  import embed_text


# ── Prompt for generating improved trigger phrases ───────────────────────────
_IMPROVE_PROMPT_TEMPLATE = """A teaching-content matching system showed the WRONG concept during class.

What the teacher said: "{transcript}"
Wrongly shown concept ID: {concept_id}

The teacher marked this as incorrect. Suggest 3-5 additional trigger phrases
that would have correctly matched the teacher's speech to the RIGHT concept.

Rules:
- Phrases should sound like natural classroom speech (Hindi-English mix is fine)
- Vary the phrasing — don't just repeat the teacher's words verbatim
- Each phrase should be 8-20 words
- Include at least one Hindi-English code-switched phrase

Return ONLY a valid JSON array of strings. No markdown, no explanation."""


async def review_wrong_matches() -> None:
    """Main entry point — process all unreviewed wrong-match logs."""
    await connect_db()

    try:
        # ── Fetch all unreviewed wrong matches ────────────────────────────────
        rows = await db.fetch_all(
            """
            SELECT fl.id, fl.transcript_snippet, fl.shown_concept_id,
                   c.title  AS concept_title,
                   s.name   AS subject
            FROM   feedback_logs fl
            LEFT   JOIN concepts c ON c.id = fl.shown_concept_id
            LEFT   JOIN subjects s ON s.id = c.subject_id
            WHERE  fl.was_correct = false
              AND  fl.reviewed    = false
            ORDER  BY fl.created_at ASC
            """
        )

        if not rows:
            print("✓  No pending feedback to review.")
            return

        print(f"\n=== Weekly Feedback Review ===")
        print(f"  Processing {len(rows)} unreviewed wrong match(es)...\n")

        for row in rows:
            row      = dict(row)
            log_id   = str(row["id"])
            snippet  = row["transcript_snippet"] or ""
            cid      = str(row["shown_concept_id"]) if row["shown_concept_id"] else "unknown"
            subject  = row["subject"] or "General"
            title    = row["concept_title"] or cid

            print(f"  [{log_id[:8]}] Concept: '{title}'")
            print(f"           Teacher said: \"{snippet[:80]}...\"")

            # ── Ask GPT-4o for improved trigger phrases ───────────────────────
            prompt = _IMPROVE_PROMPT_TEMPLATE.format(
                transcript=snippet,
                concept_id=cid,
            )

            try:
                from google.genai import types as gtypes
                cfg  = gtypes.GenerateContentConfig(temperature=0.6, max_output_tokens=300)
                resp = gemini_model.generate_content(prompt, config=cfg)
                raw_content = (resp.text or "").strip()
                raw_content = re.sub(r"<think>.*?</think>", "", raw_content, flags=re.DOTALL).strip()
                raw_content = re.sub(r"```(?:json)?", "", raw_content).strip()
                new_phrases: list[str] = json.loads(raw_content)
                if not isinstance(new_phrases, list):
                    raise ValueError("Gemini did not return a JSON array")
            except Exception as exc:
                print(f"           ✗  LLM error: {exc} — skipping.")
                continue

            print(f"           → {len(new_phrases)} new phrase(s) generated")

            # ── Embed and re-add each phrase to ChromaDB ─────────────────────
            for phrase in new_phrases:
                try:
                    embedding = embed_text(phrase)
                    add_concept(
                        {
                            "title":       phrase[:60],
                            "subject":     subject,
                            "summary":     phrase,
                            "visual_type": [],
                            # Link new phrase embeddings back to the original concept
                            "concept_id":  cid,
                        },
                        embedding,
                    )
                except Exception as exc:
                    print(f"           ✗  Embed/store error for phrase: {exc}")

            # ── Mark the feedback log as reviewed ─────────────────────────────
            await db.execute(
                "UPDATE feedback_logs SET reviewed = true WHERE id = :id",
                {"id": log_id},
            )
            print(f"           ✓  Marked as reviewed.\n")

        print(f"=== Review complete — {len(rows)} log(s) processed. ===\n")

    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(review_wrong_matches())
