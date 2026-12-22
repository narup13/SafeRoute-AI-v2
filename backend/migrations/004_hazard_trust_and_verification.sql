-- SafeRoute AI v2.0 — Migration 004 (PREVIEW ONLY — DO NOT RUN WITHOUT APPROVAL)
-- Additive PostgreSQL + PostGIS schema for Hazard Trust, Independent Confirmations & Audit Lifecycle.
-- Preserves all existing v1 tables (hazard_reports, moderation_events, user_profiles, etc.).

CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS public.hazard_reports_v2 (
    id                  TEXT PRIMARY KEY,
    type                TEXT NOT NULL CHECK (type IN ('pothole','poor_lighting','flooding','road_surface','obstruction','other')),
    edge_id             TEXT,
    location            GEOGRAPHY(Point, 4326),
    lat                 DOUBLE PRECISION CHECK (lat IS NULL OR (lat >= -90.0 AND lat <= 90.0)),
    lon                 DOUBLE PRECISION CHECK (lon IS NULL OR (lon >= -180.0 AND lon <= 180.0)),
    note                TEXT CHECK (note IS NULL OR char_length(note) <= 320),
    source_type         TEXT NOT NULL DEFAULT 'authenticated_user'
                        CHECK (source_type IN ('authenticated_user','campus_audit','imported_dataset')),
    severity            DOUBLE PRECISION NOT NULL CHECK (severity >= 0.0 AND severity <= 1.0),
    status              TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending','verified','disputed','resolved','expired')),
    trust_score         DOUBLE PRECISION NOT NULL DEFAULT 0.36
                        CHECK (trust_score >= 0.0 AND trust_score <= 1.0),
    provisional_warning BOOLEAN NOT NULL DEFAULT FALSE,
    confirm_count       INTEGER NOT NULL DEFAULT 0 CHECK (confirm_count >= 0),
    dispute_count       INTEGER NOT NULL DEFAULT 0 CHECK (dispute_count >= 0),
    duplicate_of        TEXT REFERENCES public.hazard_reports_v2(id) ON DELETE SET NULL,
    submitted_by        UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at          TIMESTAMPTZ NOT NULL,
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    reviewer_id         UUID REFERENCES auth.users(id) ON DELETE SET NULL,
    reviewer_note       TEXT CHECK (reviewer_note IS NULL OR char_length(reviewer_note) <= 320),
    reviewed_at         TIMESTAMPTZ,
    CONSTRAINT chk_hazard_has_location CHECK (edge_id IS NOT NULL OR (lat IS NOT NULL AND lon IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS idx_hazard_v2_status_expires
    ON public.hazard_reports_v2 (status, expires_at);
CREATE INDEX IF NOT EXISTS idx_hazard_v2_edge_id
    ON public.hazard_reports_v2 (edge_id) WHERE edge_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_hazard_v2_location_gist
    ON public.hazard_reports_v2 USING GIST (location);

CREATE TABLE IF NOT EXISTS public.hazard_confirmations (
    id          TEXT PRIMARY KEY,
    hazard_id   TEXT NOT NULL REFERENCES public.hazard_reports_v2(id) ON DELETE CASCADE,
    user_id     UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    vote        TEXT NOT NULL CHECK (vote IN ('confirm','dispute')),
    note        TEXT CHECK (note IS NULL OR char_length(note) <= 240),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (hazard_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_hazard_conf_hazard_id
    ON public.hazard_confirmations (hazard_id);

CREATE TABLE IF NOT EXISTS public.hazard_audit_log (
    id          TEXT PRIMARY KEY,
    hazard_id   TEXT NOT NULL REFERENCES public.hazard_reports_v2(id) ON DELETE CASCADE,
    actor_id    UUID,
    action      TEXT NOT NULL,
    from_status TEXT,
    to_status   TEXT NOT NULL,
    note        TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_hazard_audit_hazard_id
    ON public.hazard_audit_log (hazard_id, created_at);

-- Row Level Security (RLS)
ALTER TABLE public.hazard_reports_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.hazard_confirmations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.hazard_audit_log ENABLE ROW LEVEL SECURITY;

-- Public read of active non-PII summaries (service/API layer redacts note & submitted_by for public)
CREATE POLICY hazard_v2_read_active ON public.hazard_reports_v2
    FOR SELECT USING (status IN ('pending','verified','disputed'));

-- Authenticated users can insert ONLY their own report in 'pending' status (no self-verification!)
CREATE POLICY hazard_v2_insert_own ON public.hazard_reports_v2
    FOR INSERT WITH CHECK (
        auth.uid() = submitted_by
        AND status = 'pending'
        AND confirm_count = 0
        AND dispute_count = 0
        AND reviewer_id IS NULL
    );

-- Only moderator or admin roles can update hazard lifecycle status / trust scores
CREATE POLICY hazard_v2_moderator_update ON public.hazard_reports_v2
    FOR UPDATE USING (
        EXISTS (
            SELECT 1 FROM public.user_profiles p
            WHERE p.id = auth.uid() AND p.role IN ('moderator','admin')
        )
    );

-- Authenticated users can confirm/dispute ONLY other users' reports (prevents self-confirmation!)
CREATE POLICY hazard_conf_insert_independent ON public.hazard_confirmations
    FOR INSERT WITH CHECK (
        auth.uid() = user_id
        AND NOT EXISTS (
            SELECT 1 FROM public.hazard_reports_v2 h
            WHERE h.id = hazard_id AND h.submitted_by = auth.uid()
        )
    );

CREATE POLICY hazard_conf_read_own_or_mod ON public.hazard_confirmations
    FOR SELECT USING (
        auth.uid() = user_id
        OR EXISTS (
            SELECT 1 FROM public.user_profiles p
            WHERE p.id = auth.uid() AND p.role IN ('moderator','admin')
        )
    );

-- Audit log readable only by moderators/admins
CREATE POLICY hazard_audit_read_mod ON public.hazard_audit_log
    FOR SELECT USING (
        EXISTS (
            SELECT 1 FROM public.user_profiles p
            WHERE p.id = auth.uid() AND p.role IN ('moderator','admin')
        )
    );
