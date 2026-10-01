-- ============================================================
-- AI Teaching Assistant — PostgreSQL Schema  (Section 4.2)
-- Run this manually in Supabase SQL Editor OR via init_db()
-- ============================================================

-- Enable uuid extension if not already present
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- ── subjects ─────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS subjects (
    id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT UNIQUE NOT NULL
);

-- ── concepts ──────────────────────────────────────────────────
-- IMPORTANT: this table's id MUST match the concept_id used in
--            ChromaDB (vector_store.py add_concept).
CREATE TABLE IF NOT EXISTS concepts (
    id                UUID      PRIMARY KEY DEFAULT gen_random_uuid(),
    title             TEXT      NOT NULL,
    subject_id        UUID      REFERENCES subjects(id),
    summary           TEXT,
    relatable_example TEXT,
    interesting_fact  TEXT,
    visual_type       TEXT,           -- e.g. "map,image"
    created_at        TIMESTAMP DEFAULT now()
);

-- ── assets ────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS assets (
    id             UUID      PRIMARY KEY DEFAULT gen_random_uuid(),
    concept_id     UUID      REFERENCES concepts(id),
    asset_type     TEXT,               -- image | map | timeline | diagram
    asset_url      TEXT,
    source         TEXT,               -- tavily | wikimedia | unsplash | mapbox
    display_config JSONB,              -- extra rendering hints
    created_at     TIMESTAMP DEFAULT now()
);

-- ── feedback_logs ─────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS feedback_logs (
    id                  UUID      PRIMARY KEY DEFAULT gen_random_uuid(),
    transcript_snippet  TEXT,
    shown_concept_id    UUID,           -- intentionally no FK (survives concept edits)
    was_correct         BOOLEAN,
    reviewed            BOOLEAN   DEFAULT false,
    created_at          TIMESTAMP DEFAULT now()
);
