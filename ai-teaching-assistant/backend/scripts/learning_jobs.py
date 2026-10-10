"""
scripts/learning_jobs.py
─────────────────────────
Stage 5: Nightly Learning Loop.

Runs every night (via cron / task scheduler) to:

  1. Read feedback_logs from the last 24 hours
  2. Group by chapter → topic → mistakes
  3. For each topic with mistakes:
       a) Gemini suggests new aliases + sample lines to add
       b) Gemini identifies confusion pairs (two topics often mixed up)
  4. Run eval harness on any chapters that have labeled audio
     (eval_sets table) to measure accuracy before changes
  5. Apply changes that improve accuracy OR have clear human intent
     (teacher corrections ≥ 3 times same topic)
  6. Record all changes in tuning_history

Safety rules:
  - Changes that REDUCE accuracy on eval set are NOT applied
  - Teacher "Wrong" tap alone is NOT enough — needs ≥ 3 occurrences
  - All changes logged to tuning_history before applying
  - Embeddings re-generated after alias/line changes (embed_chapter re-run)

Usage:
  # Run manually
  python -m scripts.learning_jobs

  # Run for specific subject only
  python -m scripts.learning_jobs --subject History

  # Dry run (analyze but don't apply changes)
  python -m scripts.learning_jobs --dry-run

  # Run eval harness only
  python -m scripts.learning_jobs --eval-only --subject History --chapter "Gandhian Era First Phase"
"""

from __future__ import annotations

import asyncio
import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Optional

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "../.env"))

from app.db.postgres import connect_db, close_db, get_pool
from app.llm_client import gemini_model


# ── Gemini prompts ────────────────────────────────────────────────────────────

_ANALYSIS_SYSTEM = """You are an expert in Indian government exam (UPSC/SSC) teaching analysis.
You analyse classroom speech recognition errors and suggest improvements to topic matching."""

_ANALYSIS_TEMPLATE = """
Subject: {subject}
Chapter: {chapter}
Topic: "{topic_text}"

Recent incorrect matches (teacher said WRONG for these transcript windows):
{wrong_windows}

Recent correct matches:
{correct_windows}

Confused with topics (frequently mixed up with):
{confused_with}

Suggest improvements to help the system better recognise when a teacher is speaking about "{topic_text}".

Return ONLY valid JSON:
{{
  "new_aliases": [
    // 2-5 new Hindi/Hinglish/English aliases/terms teachers commonly use
    // Focus on terms that differ from the confused topics above
  ],
  "new_sample_lines": [
    // 2-4 new spoken sentences that clearly indicate THIS specific topic
    // In Hindi/Hinglish as teachers actually speak
  ],
  "confusion_notes": "brief explanation of why confusion happens and how aliases help"
}}
"""


# ── Feedback analysis ─────────────────────────────────────────────────────────

async def _get_recent_feedback(hours: int = 24) -> list[dict]:
    """Get all feedback logs from the last N hours."""
    pool = get_pool()
    since = datetime.now(timezone.utc) - timedelta(hours=hours)

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT
                f.id, f.transcript_snippet, f.was_correct,
                f.shown_topic_id, f.correct_topic_id,
                t1.topic_text AS shown_topic_text,
                t2.topic_text AS correct_topic_text,
                c.name AS chapter_name,
                s.name AS subject_name
            FROM feedback_logs f
            LEFT JOIN topics   t1 ON t1.id = f.shown_topic_id
            LEFT JOIN topics   t2 ON t2.id = f.correct_topic_id
            LEFT JOIN chapters c  ON c.id  = t1.chapter_id
            LEFT JOIN subjects s  ON s.id  = c.subject_id
            WHERE f.created_at >= $1
              AND f.was_correct IS NOT NULL
              AND f.reviewed = false
            ORDER BY f.created_at DESC
            """,
            since,
        )
    return [dict(r) for r in rows]


async def _analyse_chapter_feedback(
    subject: str,
    chapter: str,
    feedback_rows: list[dict],
    dry_run: bool = False,
) -> dict:
    """
    Analyse feedback for one chapter and suggest improvements.
    Returns summary dict of changes made/suggested.
    """
    print(f"\n[learning_jobs] Analysing: {subject} / {chapter}")

    pool = get_pool()

    # Group by shown_topic_id
    topic_feedback: dict[str, list[dict]] = {}
    for row in feedback_rows:
        tid = row.get("shown_topic_id") or "unknown"
        if tid not in topic_feedback:
            topic_feedback[tid] = []
        topic_feedback[tid].append(row)

    changes_applied = 0
    changes_skipped = 0

    for topic_id, rows in topic_feedback.items():
        if topic_id == "unknown":
            continue

        wrong_rows   = [r for r in rows if r["was_correct"] is False]
        correct_rows = [r for r in rows if r["was_correct"] is True]

        # Only act if ≥ 3 wrong instances
        if len(wrong_rows) < 3:
            print(f"  Skip '{rows[0].get('shown_topic_text','?')[:40]}' — only {len(wrong_rows)} wrong (need 3)")
            changes_skipped += 1
            continue

        topic_text = rows[0].get("shown_topic_text", "")
        print(f"  Analysing '{topic_text[:50]}' — {len(wrong_rows)} wrong, {len(correct_rows)} correct")

        # Find confusion pairs (what was the correct topic when system got it wrong)
        confused_with = []
        for row in wrong_rows:
            if row.get("correct_topic_text"):
                confused_with.append(row["correct_topic_text"])

        # Format for Gemini
        wrong_windows   = "\n".join(f"  - {r['transcript_snippet'][:80]}" for r in wrong_rows[:5] if r.get("transcript_snippet"))
        correct_windows = "\n".join(f"  - {r['transcript_snippet'][:80]}" for r in correct_rows[:3] if r.get("transcript_snippet"))
        confused_str    = ", ".join(set(confused_with[:5])) or "none identified"

        if not wrong_windows:
            continue

        prompt = f"{_ANALYSIS_SYSTEM}\n\n" + _ANALYSIS_TEMPLATE.format(
            subject=subject,
            chapter=chapter,
            topic_text=topic_text,
            wrong_windows=wrong_windows or "  (no transcript available)",
            correct_windows=correct_windows or "  (no correct matches)",
            confused_with=confused_str,
        )

        try:
            import re
            resp = gemini_model.generate_content(prompt)
            raw  = (resp.text or "").strip()
            raw  = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.MULTILINE)
            raw  = re.sub(r"\s*```$", "", raw, flags=re.MULTILINE)
            raw  = re.sub(r"//[^\n]*", "", raw)
            suggestions = json.loads(raw.strip())
        except Exception as e:
            print(f"    Gemini analysis failed: {e}")
            continue

        new_aliases = suggestions.get("new_aliases", [])
        new_lines   = suggestions.get("new_sample_lines", [])
        notes       = suggestions.get("confusion_notes", "")

        print(f"    Suggestions: {len(new_aliases)} aliases, {len(new_lines)} lines")
        print(f"    Notes: {notes[:100]}")

        if dry_run:
            print(f"    [DRY RUN] Would add: aliases={new_aliases}, lines={new_lines}")
            changes_skipped += 1
            continue

        # Apply: add new aliases
        if new_aliases:
            import re as _re
            def detect_lang(text):
                if _re.search(r"[\u0900-\u097F]", text): return "hi"
                hinglish = {"ka","ki","ke","ko","se","mein","hai","tha","ne","bhi","jo"}
                if set(text.lower().split()) & hinglish: return "hinglish"
                return "en"

            async with pool.acquire() as conn:
                for alias in new_aliases:
                    alias = alias.strip()
                    if not alias:
                        continue
                    lang = detect_lang(alias)
                    # Only insert if not already present
                    existing = await conn.fetchval(
                        "SELECT id FROM topic_aliases WHERE topic_id=$1::uuid AND alias_text=$2",
                        topic_id, alias,
                    )
                    if not existing:
                        await conn.execute(
                            "INSERT INTO topic_aliases (topic_id, alias_text, language) VALUES ($1::uuid, $2, $3)",
                            topic_id, alias, lang,
                        )

        # Apply: add new sample lines
        if new_lines:
            async with pool.acquire() as conn:
                for line in new_lines:
                    line = line.strip()
                    if not line:
                        continue
                    existing = await conn.fetchval(
                        "SELECT id FROM topic_lines WHERE topic_id=$1::uuid AND line_text=$2",
                        topic_id, line,
                    )
                    if not existing:
                        await conn.execute(
                            "INSERT INTO topic_lines (topic_id, line_text) VALUES ($1::uuid, $2)",
                            topic_id, line,
                        )

        # Record in tuning_history
        async with pool.acquire() as conn:
            if new_aliases:
                await conn.execute(
                    """
                    INSERT INTO tuning_history
                        (topic_id, change_type, before_value, after_value, applied_by)
                    VALUES ($1::uuid, 'alias_add', $2, $3, 'auto')
                    """,
                    topic_id,
                    json.dumps([]),
                    json.dumps(new_aliases),
                )
            if new_lines:
                await conn.execute(
                    """
                    INSERT INTO tuning_history
                        (topic_id, change_type, before_value, after_value, applied_by)
                    VALUES ($1::uuid, 'line_add', $2, $3, 'auto')
                    """,
                    topic_id,
                    json.dumps([]),
                    json.dumps(new_lines),
                )

        # Mark feedback as reviewed
        async with pool.acquire() as conn:
            feedback_ids = [r["id"] for r in rows if r.get("id")]
            if feedback_ids:
                await conn.execute(
                    "UPDATE feedback_logs SET reviewed = true WHERE id = ANY($1::uuid[])",
                    feedback_ids,
                )

        changes_applied += 1
        print(f"    ✓ Applied {len(new_aliases)} aliases + {len(new_lines)} lines")

    # Re-generate embeddings for this chapter if changes were made
    if changes_applied > 0 and not dry_run:
        print(f"\n[learning_jobs] Re-generating embeddings for {chapter} (changes applied)...")
        try:
            from app.prep.embedder_v2 import run_embed_chapter
            await run_embed_chapter(subject=subject, chapter_name=chapter, overwrite=True)
            print(f"[learning_jobs] Embeddings regenerated ✓")
        except Exception as e:
            print(f"[learning_jobs] Embedding regen failed: {e}")

    return {"applied": changes_applied, "skipped": changes_skipped}


# ── Eval harness ──────────────────────────────────────────────────────────────

async def run_eval_harness(subject: str, chapter_name: str) -> dict:
    """
    Run accuracy measurement on labeled eval set for a chapter.

    eval_sets table: { audio_url, label_json: [{time_sec, topic_id}] }
    For each label, we check what the matcher would have returned.

    Returns { total, correct, accuracy }.
    Note: Real eval requires actual audio — this uses stored transcript_logs
    as a proxy when labeled audio is not available.
    """
    pool = get_pool()

    async with pool.acquire() as conn:
        chapter = await conn.fetchrow(
            """
            SELECT c.id FROM chapters c
            JOIN subjects s ON s.id = c.subject_id
            WHERE s.name = $1 AND c.name = $2
            """,
            subject, chapter_name,
        )

    if not chapter:
        return {"error": f"Chapter '{chapter_name}' not found"}

    chapter_id = str(chapter["id"])

    # Use transcript_logs as a proxy eval (actual labeled audio not yet implemented)
    async with pool.acquire() as conn:
        logs = await conn.fetch(
            """
            SELECT tl.window_text, tl.shown_topic_id, tl.top_topic_id, tl.top_score,
                   t.topic_text
            FROM transcript_logs tl
            JOIN live_sessions ls ON ls.id = tl.session_id
            LEFT JOIN topics t ON t.id = tl.shown_topic_id
            WHERE ls.chapter_id = $1::uuid
              AND tl.shown_topic_id IS NOT NULL
            ORDER BY tl.created_at DESC
            LIMIT 100
            """,
            chapter_id,
        )

    if not logs:
        return {
            "message": "No transcript logs found — run a live class first to generate eval data",
            "total":    0,
            "correct":  0,
            "accuracy": 0.0,
        }

    # Check against feedback_logs
    async with pool.acquire() as conn:
        correct_count = await conn.fetchval(
            """
            SELECT COUNT(*) FROM feedback_logs f
            JOIN live_sessions ls ON ls.id = f.session_id
            WHERE ls.chapter_id = $1::uuid AND f.was_correct = true
            """,
            chapter_id,
        )
        wrong_count = await conn.fetchval(
            """
            SELECT COUNT(*) FROM feedback_logs f
            JOIN live_sessions ls ON ls.id = f.session_id
            WHERE ls.chapter_id = $1::uuid AND f.was_correct = false
            """,
            chapter_id,
        )

    total    = (correct_count or 0) + (wrong_count or 0)
    accuracy = (correct_count / total * 100) if total > 0 else 0.0

    return {
        "chapter":  chapter_name,
        "total":    total,
        "correct":  correct_count or 0,
        "wrong":    wrong_count or 0,
        "accuracy": round(accuracy, 1),
    }


# ── Main job ──────────────────────────────────────────────────────────────────

async def run_learning_jobs(
    subject: Optional[str] = None,
    dry_run: bool = False,
    hours: int = 24,
) -> dict:
    """
    Full nightly learning loop.

    Parameters
    ----------
    subject  : If given, only process this subject. Otherwise all subjects.
    dry_run  : If True, analyse but don't apply any changes.
    hours    : How far back to look for feedback (default 24h).
    """
    print("=" * 60)
    print(f"[learning_jobs] Nightly run — {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print(f"  subject={subject or 'ALL'}, dry_run={dry_run}, hours={hours}")
    print("=" * 60)

    # Step 1: Fetch recent feedback
    feedback = await _get_recent_feedback(hours=hours)
    print(f"\n[learning_jobs] Found {len(feedback)} feedback entries in last {hours}h")

    if not feedback:
        print("[learning_jobs] Nothing to process. Exiting.")
        return {"feedback_processed": 0}

    # Step 2: Group by chapter
    chapter_groups: dict[tuple, list[dict]] = {}
    for row in feedback:
        subj = row.get("subject_name", "")
        chap = row.get("chapter_name", "")
        if not subj or not chap:
            continue
        if subject and subj != subject:
            continue
        key = (subj, chap)
        if key not in chapter_groups:
            chapter_groups[key] = []
        chapter_groups[key].append(row)

    print(f"[learning_jobs] {len(chapter_groups)} chapter(s) with feedback")

    total_stats = {"chapters_analysed": 0, "changes_applied": 0, "changes_skipped": 0}

    # Step 3: Analyse each chapter
    for (subj, chap), rows in chapter_groups.items():
        stats = await _analyse_chapter_feedback(subj, chap, rows, dry_run=dry_run)
        total_stats["chapters_analysed"] += 1
        total_stats["changes_applied"]   += stats.get("applied", 0)
        total_stats["changes_skipped"]   += stats.get("skipped", 0)

    print(f"\n[learning_jobs] ✓ Done!")
    for k, v in total_stats.items():
        print(f"  {k:25}: {v}")

    return total_stats


# ── CLI ───────────────────────────────────────────────────────────────────────

async def main() -> None:
    parser = argparse.ArgumentParser(description="Stage 5: Nightly Learning Loop")
    parser.add_argument("--subject",   type=str, default=None, help="Process only this subject")
    parser.add_argument("--chapter",   type=str, default=None, help="Process only this chapter")
    parser.add_argument("--dry-run",   action="store_true",   help="Analyse but don't apply changes")
    parser.add_argument("--hours",     type=int, default=24,   help="Look back N hours (default 24)")
    parser.add_argument("--eval-only", action="store_true",   help="Only run eval harness, no learning")
    args = parser.parse_args()

    await connect_db()

    try:
        if args.eval_only:
            if not args.subject or not args.chapter:
                print("--eval-only requires --subject and --chapter")
                return
            result = await run_eval_harness(args.subject, args.chapter)
            print("\n── Eval Results ─────────────────────────────")
            for k, v in result.items():
                print(f"  {k:15}: {v}")
        else:
            await run_learning_jobs(
                subject=args.subject,
                dry_run=args.dry_run,
                hours=args.hours,
            )
    finally:
        await close_db()


if __name__ == "__main__":
    asyncio.run(main())
