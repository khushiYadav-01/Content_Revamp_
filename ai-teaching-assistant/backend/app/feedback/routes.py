"""
app/feedback/routes.py
───────────────────────
Feedback Loop REST endpoints (Section 9).

Endpoints
─────────
POST /feedback
    Log a teacher/student feedback event (correct or wrong match).
    Stored in feedback_logs table; consumed by weekly_feedback_review.py.

GET /feedback/stats
    Quick summary of feedback counts — useful for a dashboard.

GET /feedback/pending
    Return all unreviewed wrong matches — used by the weekly review script
    for manual inspection or UI-level review.
"""

from typing    import Optional
from fastapi   import APIRouter, HTTPException
from pydantic  import BaseModel, Field
from app.db.postgres import db

router = APIRouter(prefix="/feedback", tags=["feedback"])


# ── Request / Response schemas ────────────────────────────────────────────────

class FeedbackRequest(BaseModel):
    transcript_snippet: str  = Field(..., description="The speech window that triggered the match")
    shown_concept_id:   Optional[str] = Field(None, description="UUID of the concept that was displayed")
    was_correct:        bool = Field(..., description="True = teacher confirmed correct; False = wrong")


class FeedbackResponse(BaseModel):
    status:     str
    message:    str


# ── POST /feedback ─────────────────────────────────────────────────────────────

@router.post("", response_model=FeedbackResponse, summary="Log concept feedback")
async def log_feedback(body: FeedbackRequest) -> FeedbackResponse:
    """
    Log whether the concept shown during class was correct or wrong.

    Called by the FeedbackButton component in the React frontend.
    Wrong matches (was_correct=False) are later reviewed by
    scripts/weekly_feedback_review.py which generates improved trigger phrases.
    """
    import re as _re
    _UUID_RE = _re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', _re.I)

    # Only pass a UUID if it's actually a valid UUID format; otherwise NULL
    concept_id_val = body.shown_concept_id
    if concept_id_val and not _UUID_RE.match(concept_id_val):
        concept_id_val = None   # non-UUID fallback IDs stored as NULL

    try:
        await db.execute(
            """
            INSERT INTO feedback_logs
                (transcript_snippet, shown_concept_id, was_correct)
            VALUES
                (:t, :c, :w)
            """,
            {
                "t": body.transcript_snippet or "",
                "c": concept_id_val,
                "w": body.was_correct,
            },
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"DB error: {exc}")

    return FeedbackResponse(
        status="logged",
        message="Feedback recorded. Thank you!",
    )


# ── GET /feedback/stats ────────────────────────────────────────────────────────

@router.get("/stats", summary="Feedback summary statistics")
async def feedback_stats() -> dict:
    """
    Return aggregate counts of feedback events.
    Useful for a teacher dashboard showing match accuracy over time.
    """
    row = await db.fetch_one(
        """
        SELECT
            COUNT(*)                                        AS total,
            COUNT(*) FILTER (WHERE was_correct = true)     AS correct,
            COUNT(*) FILTER (WHERE was_correct = false)    AS wrong,
            COUNT(*) FILTER (WHERE was_correct = false
                             AND reviewed = false)          AS pending_review
        FROM feedback_logs
        """
    )
    if not row:
        return {"total": 0, "correct": 0, "wrong": 0, "pending_review": 0}

    total   = row["total"]   or 0
    correct = row["correct"] or 0
    wrong   = row["wrong"]   or 0

    return {
        "total":           total,
        "correct":         correct,
        "wrong":           wrong,
        "pending_review":  row["pending_review"] or 0,
        "accuracy_pct":    round(correct / total * 100, 1) if total else None,
    }


# ── GET /feedback/pending ──────────────────────────────────────────────────────

@router.get("/pending", summary="List unreviewed wrong matches")
async def pending_feedback(limit: int = 50) -> list[dict]:
    """
    Return the N most recent unreviewed wrong-match feedback entries.
    Used by the weekly review script and optional admin UI.
    """
    rows = await db.fetch_all(
        """
        SELECT id, transcript_snippet, shown_concept_id, created_at
        FROM   feedback_logs
        WHERE  was_correct = false AND reviewed = false
        ORDER  BY created_at DESC
        LIMIT  :limit
        """,
        {"limit": limit},
    )
    return [dict(r) for r in rows]
