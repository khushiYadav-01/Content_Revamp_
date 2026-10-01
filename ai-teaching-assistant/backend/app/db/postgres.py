"""
app/db/postgres.py
──────────────────
Async PostgreSQL client (via Supabase or any Postgres instance).

Provides:
  - db        : databases.Database instance — use for all async queries
  - engine    : SQLAlchemy engine — used for table creation / migrations
  - init_db() : create all tables if they don't already exist
  - close_db(): disconnect cleanly on app shutdown

SQL Schema (Section 4.2)
─────────────────────────
  subjects      – master list of subjects (History, Geography, …)
  concepts      – one row per concept; id == concept_id in ChromaDB
  assets        – images / maps / timelines fetched from content-sourcing APIs
  feedback_logs – teacher/student "Wrong" feedback; used by weekly review job
"""

import os
from databases import Database
from sqlalchemy import (
    create_engine, MetaData, Table, Column,
    String, Text, Boolean, TIMESTAMP, JSON,
    ForeignKey,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from dotenv import load_dotenv

load_dotenv()

_POSTGRES_URL: str = os.getenv("POSTGRES_URL", "")

# ── Async database handle (used by FastAPI routes & scripts) ──────────────────
db = Database(_POSTGRES_URL)

# ── Sync engine (used only for DDL / table creation) ─────────────────────────
engine = create_engine(_POSTGRES_URL.replace("postgresql+asyncpg", "postgresql"), echo=False)
metadata = MetaData()

# ── Table definitions ─────────────────────────────────────────────────────────

subjects_table = Table(
    "subjects",
    metadata,
    Column("id",   UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()),
    Column("name", Text, unique=True, nullable=False),
)

concepts_table = Table(
    "concepts",
    metadata,
    # id MUST match the concept_id written into ChromaDB (Section 4.2)
    Column("id",                UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()),
    Column("title",             Text, nullable=False),
    Column("subject_id",        UUID(as_uuid=True), ForeignKey("subjects.id")),
    Column("summary",           Text),
    Column("relatable_example", Text),
    Column("interesting_fact",  Text),
    Column("visual_type",       Text),     # comma-separated e.g. "map,image"
    Column("created_at",        TIMESTAMP, server_default=func.now()),
)

assets_table = Table(
    "assets",
    metadata,
    Column("id",             UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()),
    Column("concept_id",     UUID(as_uuid=True), ForeignKey("concepts.id")),
    Column("asset_type",     Text),   # image | map | timeline | diagram
    Column("asset_url",      Text),
    Column("source",         Text),   # tavily | wikimedia | unsplash | mapbox
    Column("display_config", JSON),   # extra rendering hints (lat/lng for maps, etc.)
    Column("created_at",     TIMESTAMP, server_default=func.now()),
)

feedback_logs_table = Table(
    "feedback_logs",
    metadata,
    Column("id",                  UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()),
    Column("transcript_snippet",  Text),
    Column("shown_concept_id",    UUID(as_uuid=True)),   # not FK so it survives concept edits
    Column("was_correct",         Boolean),
    Column("reviewed",            Boolean, default=False),
    Column("created_at",          TIMESTAMP, server_default=func.now()),
)


# ── Lifecycle helpers ─────────────────────────────────────────────────────────

async def connect_db() -> None:
    """Call on FastAPI startup."""
    await db.connect()


async def close_db() -> None:
    """Call on FastAPI shutdown."""
    await db.disconnect()


def init_db() -> None:
    """
    Create all tables that don't already exist.
    Run once during setup or from a migration script:

        cd backend
        python -c "from app.db.postgres import init_db; init_db()"
    """
    metadata.create_all(engine)
    print("✓  Postgres tables created (or already exist).")


# ── Convenience query helpers ─────────────────────────────────────────────────

async def get_or_create_subject(name: str) -> str:
    """Return the UUID of a subject, creating it if it doesn't exist."""
    row = await db.fetch_one(
        "SELECT id FROM subjects WHERE name = :name", {"name": name}
    )
    if row:
        return str(row["id"])
    new_id = await db.execute(
        "INSERT INTO subjects (name) VALUES (:name) ON CONFLICT (name) DO NOTHING RETURNING id",
        {"name": name},
    )
    # If INSERT returned nothing (race condition), re-fetch
    if not new_id:
        row = await db.fetch_one("SELECT id FROM subjects WHERE name = :name", {"name": name})
        return str(row["id"])
    return str(new_id)


async def get_concept(concept_id: str) -> dict | None:
    """Fetch full concept details from Postgres by UUID."""
    row = await db.fetch_one(
        """
        SELECT c.id, c.title, c.summary, c.relatable_example,
               c.interesting_fact, c.visual_type, s.name AS subject
        FROM   concepts c
        JOIN   subjects s ON s.id = c.subject_id
        WHERE  c.id = :cid
        """,
        {"cid": concept_id},
    )
    return dict(row) if row else None


async def get_assets_for_concept(concept_id: str) -> list[dict]:
    """Return all assets linked to a concept."""
    rows = await db.fetch_all(
        "SELECT * FROM assets WHERE concept_id = :cid ORDER BY created_at",
        {"cid": concept_id},
    )
    return [dict(r) for r in rows]
