"""
app/db/postgres.py
───────────────────
Async PostgreSQL client (asyncpg) for the Visual Scrapbook v2 schema.

Provides:
  - connect_db / close_db  — lifecycle hooks (called from FastAPI lifespan)
  - init_db                — create tables from schema.sql
  - drop_all               — DANGER: drops all v2 tables (used by init_fresh_db)
  - get_chapter_topics     — load all topics for a chapter (live matching)
  - get_approved_assets    — load approved assets for a topic
  - save_transcript_log    — log a matching window
  - save_feedback          — save teacher correction or asset action
  - upsert_subject/chapter/topic — used by sheet_sync
"""

from __future__ import annotations

import os
import pathlib
import asyncpg

_pool: asyncpg.Pool | None = None


# ── Connection lifecycle ──────────────────────────────────────────────────────

async def connect_db() -> None:
    global _pool
    dsn = os.environ["POSTGRES_URL"].replace("postgresql+asyncpg://", "postgresql://")
    _pool = await asyncpg.create_pool(dsn, min_size=1, max_size=5)


async def close_db() -> None:
    global _pool
    if _pool:
        await _pool.close()
        _pool = None


def get_pool() -> asyncpg.Pool:
    if _pool is None:
        raise RuntimeError("DB pool not initialised — call connect_db() first")
    return _pool


# ── Schema management ─────────────────────────────────────────────────────────

async def init_db() -> None:
    """Create all tables from schema.sql (safe — uses CREATE IF NOT EXISTS)."""
    schema_path = pathlib.Path(__file__).parent / "schema.sql"
    sql = schema_path.read_text(encoding="utf-8")
    async with get_pool().acquire() as conn:
        await conn.execute(sql)
    print("[db] Schema applied ✓")


async def drop_all() -> None:
    """
    DROP all v2 tables in dependency order.
    DANGER: destroys all data. Used only by init_fresh_db script.
    """
    tables = [
        "tuning_history", "eval_sets", "feedback_logs",
        "transcript_logs", "live_sessions", "map_layers",
        "assets", "slides", "topic_embeddings",
        "topic_lines", "topic_aliases", "topics",
        "chapters", "subjects",
        # old v1 tables (clean up if present)
        "concepts", "feedback_logs",
    ]
    async with get_pool().acquire() as conn:
        for t in tables:
            await conn.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
    print("[db] All tables dropped ✓")


# ── Upsert helpers (used by sheet_sync) ──────────────────────────────────────

async def upsert_subject(name: str) -> str:
    """Insert or get subject by name. Returns UUID as str."""
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO subjects (name) VALUES ($1)
            ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name
            RETURNING id
            """,
            name,
        )
        return str(row["id"])


async def upsert_chapter(
    subject_id: str,
    name: str,
    unit: str | None = None,
    ppt_url: str | None = None,
    sheet_row_id: str | None = None,
) -> str:
    """Insert or update chapter. Returns UUID as str."""
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO chapters (subject_id, name, unit, ppt_url, sheet_row_id)
            VALUES ($1::uuid, $2, $3, $4, $5)
            ON CONFLICT (subject_id, name)
            DO UPDATE SET
                unit         = EXCLUDED.unit,
                ppt_url      = EXCLUDED.ppt_url,
                sheet_row_id = EXCLUDED.sheet_row_id
            RETURNING id
            """,
            subject_id, name, unit, ppt_url, sheet_row_id,
        )
        return str(row["id"])


async def upsert_topic(
    chapter_id: str,
    topic_slug: str,
    topic_text: str,
    order_index: int,
) -> str:
    """Insert or update topic. Returns UUID as str."""
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO topics (chapter_id, topic_slug, topic_text, order_index)
            VALUES ($1::uuid, $2, $3, $4)
            ON CONFLICT (chapter_id, topic_slug)
            DO UPDATE SET
                topic_text  = EXCLUDED.topic_text,
                order_index = EXCLUDED.order_index
            RETURNING id
            """,
            chapter_id, topic_slug, topic_text, order_index,
        )
        return str(row["id"])


async def save_topic_aliases(topic_id: str, aliases: list[dict]) -> None:
    """
    aliases = [{"text": "...", "language": "en"}, ...]
    Replaces all existing aliases for the topic.
    """
    async with get_pool().acquire() as conn:
        await conn.execute(
            "DELETE FROM topic_aliases WHERE topic_id = $1::uuid", topic_id
        )
        await conn.executemany(
            "INSERT INTO topic_aliases (topic_id, alias_text, language) VALUES ($1::uuid, $2, $3)",
            [(topic_id, a["text"], a["language"]) for a in aliases],
        )


async def save_topic_lines(topic_id: str, lines: list[dict]) -> None:
    """
    lines = [{"text": "...", "embedding": [float, ...]}, ...]
    Replaces all existing lines for the topic.
    """
    async with get_pool().acquire() as conn:
        await conn.execute(
            "DELETE FROM topic_lines WHERE topic_id = $1::uuid", topic_id
        )
        for line in lines:
            emb = line.get("embedding")
            emb_str = f"[{','.join(str(x) for x in emb)}]" if emb else None
            await conn.execute(
                "INSERT INTO topic_lines (topic_id, line_text, embedding) VALUES ($1::uuid, $2, $3::vector)",
                topic_id, line["text"], emb_str,
            )


async def save_topic_embedding(topic_id: str, embedding: list[float], model_name: str) -> None:
    """Save or update the master embedding for a topic."""
    emb_str = f"[{','.join(str(x) for x in embedding)}]"
    async with get_pool().acquire() as conn:
        await conn.execute(
            """
            INSERT INTO topic_embeddings (topic_id, embedding, model_name)
            VALUES ($1::uuid, $2::vector, $3)
            ON CONFLICT (topic_id, model_name)
            DO UPDATE SET embedding = EXCLUDED.embedding, updated_at = now()
            """,
            topic_id, emb_str, model_name,
        )


# ── Live class queries ────────────────────────────────────────────────────────

async def get_chapter_topics(chapter_id: str) -> list[dict]:
    """
    Load all topics for a chapter with their embeddings.
    Used at class start to build the in-memory numpy matrix.

    Returns list of:
      { topic_id, topic_slug, topic_text, order_index, embedding, aliases }
    """
    async with get_pool().acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT
                t.id           AS topic_id,
                t.topic_slug,
                t.topic_text,
                t.order_index,
                te.embedding::text AS embedding
            FROM topics t
            LEFT JOIN topic_embeddings te
                ON te.topic_id = t.id
            WHERE t.chapter_id = $1::uuid
            ORDER BY t.order_index
            """,
            chapter_id,
        )

        # Fetch aliases for each topic
        result = []
        for row in rows:
            aliases = await conn.fetch(
                "SELECT alias_text, language FROM topic_aliases WHERE topic_id = $1::uuid",
                row["topic_id"],
            )
            emb = None
            if row["embedding"]:
                # Parse postgres vector string "[0.1,0.2,...]"
                import json
                emb = json.loads(row["embedding"])

            result.append({
                "topic_id":    str(row["topic_id"]),
                "topic_slug":  row["topic_slug"],
                "topic_text":  row["topic_text"],
                "order_index": row["order_index"],
                "embedding":   emb,
                "aliases":     [r["alias_text"] for r in aliases],
            })
        return result


async def get_chapter_by_name(subject_name: str, chapter_name: str) -> dict | None:
    """Get chapter dict by subject + chapter name."""
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT c.id, c.name, c.ppt_url, c.unit, s.name AS subject_name
            FROM chapters c
            JOIN subjects s ON s.id = c.subject_id
            WHERE s.name = $1 AND c.name = $2
            """,
            subject_name, chapter_name,
        )
        if not row:
            return None
        d = dict(row)
        d["id"] = str(d["id"])
        return d


async def get_topic_summary(topic_id: str) -> dict:
    """Get summary data for a topic."""
    import json as _json
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow(
            "SELECT summary, key_points, time_period, quick_fact FROM topics WHERE id=$1::uuid",
            topic_id,
        )
        if not row:
            return {}
        kp = row["key_points"]
        return {
            "summary":     row["summary"] or "",
            "key_points":  _json.loads(kp) if kp else [],
            "time_period": row["time_period"] or "",
            "quick_fact":  row["quick_fact"] or "",
        }


async def get_chapter_live_content(topic_ids: list[str]) -> dict[str, dict]:
    """
    Everything the board needs for a chapter, loaded once at class start:
      { topic_id: {"assets": [...approved], "summary": {...}, "storyboard": {...}|None} }

    Two queries for the whole chapter, so nothing is fetched while the teacher
    is speaking. `to_jsonb(t)` is used so optional columns (summary, storyboard)
    that an older database does not have yet simply come back missing.
    """
    import json as _json

    def _as_json(value, default):
        if value is None:
            return default
        if isinstance(value, (dict, list)):
            return value
        try:
            return _json.loads(value)
        except (TypeError, ValueError):
            return default

    content: dict[str, dict] = {
        tid: {"assets": [], "summary": {}, "storyboard": None} for tid in topic_ids
    }
    if not topic_ids:
        return content

    async with get_pool().acquire() as conn:
        topic_rows = await conn.fetch(
            "SELECT t.id::text AS id, to_jsonb(t) AS row FROM topics t WHERE t.id = ANY($1::uuid[])",
            topic_ids,
        )
        asset_rows = await conn.fetch(
            """
            SELECT id::text AS id, topic_id::text AS topic_id, asset_type, cdn_url,
                   source_url, source, license, score, order_index, display_config
            FROM assets
            WHERE topic_id = ANY($1::uuid[]) AND status = 'approved'
            ORDER BY score DESC NULLS LAST, order_index ASC
            """,
            topic_ids,
        )

    for r in topic_rows:
        row = _as_json(r["row"], {})
        content[r["id"]]["summary"] = {
            "summary":     row.get("summary") or "",
            "key_points":  _as_json(row.get("key_points"), []),
            "time_period": row.get("time_period") or "",
            "quick_fact":  row.get("quick_fact") or "",
        }
        content[r["id"]]["storyboard"] = _as_json(row.get("storyboard"), None)

    for a in asset_rows:
        asset = dict(a)
        topic_id = asset.pop("topic_id")
        asset["display_config"] = _as_json(asset["display_config"], {})
        content[topic_id]["assets"].append(asset)

    return content


async def get_approved_assets(topic_id: str) -> list[dict]:
    """Get all approved assets for a topic, ordered by score desc."""
    async with get_pool().acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, asset_type, cdn_url, source_url, source, license,
                   score, order_index, display_config
            FROM assets
            WHERE topic_id = $1::uuid AND status = 'approved'
            ORDER BY score DESC, order_index ASC
            """,
            topic_id,
        )
        result = []
        for r in rows:
            d = dict(r)
            d["id"] = str(d["id"]) if d.get("id") else None
            result.append(d)
        return result
    """Get all approved assets for a topic, ordered by score desc."""
    async with get_pool().acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id, asset_type, cdn_url, source_url, source, license,
                   score, order_index, display_config
            FROM assets
            WHERE topic_id = $1::uuid AND status = 'approved'
            ORDER BY score DESC, order_index ASC
            """,
            topic_id,
        )
        # Serialize all fields to JSON-safe types (UUID → str, etc.)
        result = []
        for r in rows:
            d = dict(r)
            d["id"] = str(d["id"]) if d.get("id") else None
            result.append(d)
        return result


async def get_topic_by_id(topic_id: str) -> dict | None:
    """Get topic details by UUID."""
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT t.id, t.topic_slug, t.topic_text, t.order_index,
                   c.name AS chapter_name, s.name AS subject_name
            FROM topics t
            JOIN chapters c ON c.id = t.chapter_id
            JOIN subjects s ON s.id = c.subject_id
            WHERE t.id = $1::uuid
            """,
            topic_id,
        )
        if not row:
            return None
        d = dict(row)
        d["id"] = str(d["id"])
        return d


# ── Logging ───────────────────────────────────────────────────────────────────

async def create_live_session(chapter_id: str) -> str:
    """Create a new live session record. Returns session UUID."""
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow(
            "INSERT INTO live_sessions (chapter_id) VALUES ($1::uuid) RETURNING id",
            chapter_id,
        )
        return str(row["id"])


async def end_live_session(session_id: str) -> None:
    async with get_pool().acquire() as conn:
        await conn.execute(
            "UPDATE live_sessions SET ended_at = now() WHERE id = $1::uuid",
            session_id,
        )


async def save_transcript_log(
    session_id: str,
    window_text: str,
    top_topic_id: str | None,
    top_score: float | None,
    shown_topic_id: str | None,
) -> None:
    async with get_pool().acquire() as conn:
        await conn.execute(
            """
            INSERT INTO transcript_logs
                (session_id, window_text, top_topic_id, top_score, shown_topic_id)
            VALUES ($1::uuid, $2, $3::uuid, $4, $5::uuid)
            """,
            session_id, window_text,
            top_topic_id, top_score, shown_topic_id,
        )


async def save_feedback(
    session_id: str | None,
    transcript_snippet: str | None,
    shown_topic_id: str | None,
    correct_topic_id: str | None,
    was_correct: bool | None,
    asset_id: str | None = None,
    asset_action: str | None = None,
    asset_type_suggestion: str | None = None,
    reject_reason: str | None = None,
) -> None:
    async with get_pool().acquire() as conn:
        await conn.execute(
            """
            INSERT INTO feedback_logs (
                session_id, transcript_snippet, shown_topic_id,
                correct_topic_id, was_correct, asset_id,
                asset_action, asset_type_suggestion, reject_reason
            ) VALUES (
                $1::uuid, $2, $3::uuid,
                $4::uuid, $5, $6::uuid,
                $7, $8, $9
            )
            """,
            session_id, transcript_snippet, shown_topic_id,
            correct_topic_id, was_correct, asset_id,
            asset_action, asset_type_suggestion, reject_reason,
        )


# ── Asset helpers (used by visual_builder + review_app) ─────────────────────

async def save_asset(
    topic_id: str,
    asset_type: str,
    source_url: str | None,
    source: str,
    license: str | None = None,
    score: float | None = None,
    display_config: dict | None = None,
) -> str:
    """Insert a new asset (pending status). Returns UUID."""
    import json as _json
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO assets
                (topic_id, asset_type, source_url, source, license, score, display_config)
            VALUES ($1::uuid, $2, $3, $4, $5, $6, $7::jsonb)
            RETURNING id
            """,
            topic_id, asset_type, source_url, source, license, score,
            _json.dumps(display_config) if display_config else None,
        )
        return str(row["id"])


async def update_asset_status(
    asset_id: str,
    status: str,
    cdn_url: str | None = None,
    reject_reason: str | None = None,
) -> None:
    async with get_pool().acquire() as conn:
        await conn.execute(
            """
            UPDATE assets
            SET status = $2, cdn_url = COALESCE($3, cdn_url),
                reject_reason = COALESCE($4, reject_reason)
            WHERE id = $1::uuid
            """,
            asset_id, status, cdn_url, reject_reason,
        )


async def get_pending_assets(topic_id: str | None = None) -> list[dict]:
    """Get all pending assets, optionally filtered by topic."""
    async with get_pool().acquire() as conn:
        if topic_id:
            rows = await conn.fetch(
                """
                SELECT a.*, t.topic_text, c.name AS chapter_name
                FROM assets a
                JOIN topics t ON t.id = a.topic_id
                JOIN chapters c ON c.id = t.chapter_id
                WHERE a.topic_id = $1::uuid AND a.status = 'pending'
                ORDER BY a.score DESC
                """,
                topic_id,
            )
        else:
            rows = await conn.fetch(
                """
                SELECT a.*, t.topic_text, c.name AS chapter_name
                FROM assets a
                JOIN topics t ON t.id = a.topic_id
                JOIN chapters c ON c.id = t.chapter_id
                WHERE a.status = 'pending'
                ORDER BY a.score DESC
                """,
            )
        return [dict(r) for r in rows]
