-- SafeRoute AI Phase 2: PostgreSQL + PostGIS Schema (Supabase / Neon compatible)
-- Run this migration once against your Supabase or Neon database SQL editor.

CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS snapshots (
    id TEXT PRIMARY KEY,
    graph_version TEXT NOT NULL,
    evidence_version TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    model_version TEXT NOT NULL,
    data_mode TEXT NOT NULL,
    is_synthetic BOOLEAN NOT NULL DEFAULT FALSE,
    verified_reports_merged INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    license TEXT NOT NULL,
    resolution TEXT NOT NULL,
    retrieved_at TIMESTAMPTZ NOT NULL,
    reliability REAL NOT NULL CHECK (reliability >= 0 AND reliability <= 1),
    provenance_url TEXT NOT NULL,
    is_synthetic BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS hazard_reports (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    edge_id TEXT,
    lat DOUBLE PRECISION,
    lon DOUBLE PRECISION,
    geom GEOGRAPHY(POINT, 4326),
    note TEXT,
    created_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending_review'
        CHECK (status IN ('pending_review', 'approved', 'rejected', 'duplicate', 'expired')),
    duplicate_of TEXT REFERENCES hazard_reports(id) ON DELETE SET NULL,
    reviewer_note TEXT,
    reviewed_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_hazard_reports_status_created
    ON hazard_reports (status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_hazard_reports_edge_type
    ON hazard_reports (edge_id, type, status);
CREATE INDEX IF NOT EXISTS idx_hazard_reports_geom
    ON hazard_reports USING GIST (geom);

CREATE TABLE IF NOT EXISTS moderation_events (
    id BIGSERIAL PRIMARY KEY,
    report_id TEXT NOT NULL REFERENCES hazard_reports(id) ON DELETE CASCADE,
    action TEXT NOT NULL CHECK (action IN ('approve', 'reject', 'mark_duplicate')),
    reviewer_note TEXT,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_moderation_events_report
    ON moderation_events (report_id, created_at DESC);
