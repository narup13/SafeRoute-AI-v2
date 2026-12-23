-- SafeRoute AI v2.0 — Migration 004 (SECURITY-HARDENED, REVIEW BEFORE EXECUTION)
-- Additive PostgreSQL 15+/17 + PostGIS schema for Hazard Trust, Independent Confirmations & Audit Lifecycle.
--
-- Prerequisites:
--   1. Supabase Auth schema (`auth.users`, `auth.uid()`)
--   2. Migration 001 (`001_postgis_hazard_reports.sql` — enables `postgis`)
--   3. Migration 002 (`002_users_and_roles.sql` — creates `public.user_profiles` and `public.has_role(TEXT[])`)
--   Note: Migration 003 (`road_segment_evidence`) is OPTIONAL and NOT required by Migration 004.
--
-- Security guarantees:
--   - Wrapped in BEGIN/COMMIT for atomic execution.
--   - Verifies prerequisites and detects incompatible pre-existing table schemas (fails loudly).
--   - Safely repeatable on a clean or compatible Migration 004 schema (IF NOT EXISTS / DROP ... IF EXISTS).
--   - Zero destructive operations on v1 tables or user data.
--   - Explicit least-privilege grants: revokes ALL direct access from PUBLIC, anon, authenticated on base tables.
--   - Public sanitized reads go through `public.hazard_reports_v2_public` (security_barrier view omitting private fields).
--   - SECURITY DEFINER helper `is_active_independent_hazard()` prevents RLS visibility bypass of self-confirmation checks.
--   - Integrity triggers prevent tampering with server-controlled fields and protect audit history.
--   - Audit log uses ON DELETE RESTRICT (no silent cascade wipe on user/report deletion).

BEGIN;

-- 1. Ensure PostGIS is available and keep search_path explicit for this transaction.
CREATE EXTENSION IF NOT EXISTS postgis;
SET LOCAL search_path = public, extensions, pg_temp;

-- 2. Prerequisite & PostGIS schema verification (fail loudly if anything is missing).
DO $$
DECLARE
    v_postgis_schema TEXT;
BEGIN
    SELECT n.nspname INTO v_postgis_schema
    FROM pg_extension e
    JOIN pg_namespace n ON n.oid = e.extnamespace
    WHERE e.extname = 'postgis';

    IF v_postgis_schema IS NULL THEN
        RAISE EXCEPTION 'Migration 004 prerequisite missing: postgis extension is not installed.';
    END IF;

    IF v_postgis_schema NOT IN ('public', 'extensions') THEN
        RAISE EXCEPTION 'Migration 004 compatibility check failed: postgis is installed in schema "%". Expected "public" or "extensions".', v_postgis_schema;
    END IF;

    IF to_regtype('geography') IS NULL THEN
        RAISE EXCEPTION 'Migration 004 compatibility check failed: PostGIS type "geography" is not visible on search_path (%).', current_setting('search_path');
    END IF;

    IF to_regclass('auth.users') IS NULL THEN
        RAISE EXCEPTION 'Migration 004 prerequisite missing: auth.users does not exist (Supabase Auth required).';
    END IF;

    IF to_regclass('public.user_profiles') IS NULL THEN
        RAISE EXCEPTION 'Migration 004 prerequisite missing: public.user_profiles does not exist. Apply migration 002 first.';
    END IF;

    IF to_regprocedure('public.has_role(text[])') IS NULL THEN
        RAISE EXCEPTION 'Migration 004 prerequisite missing: public.has_role(text[]) does not exist. Apply migration 002 first.';
    END IF;
END
$$;

-- 3. Detect incompatible pre-existing tables BEFORE running CREATE TABLE IF NOT EXISTS.
DO $$
DECLARE
    v_missing TEXT[];
BEGIN
    IF to_regclass('public.hazard_reports_v2') IS NOT NULL THEN
        SELECT array_agg(req.col) INTO v_missing
        FROM (VALUES
            ('id', 'text'),
            ('type', 'text'),
            ('edge_id', 'text'),
            ('location', 'geography'),
            ('lat', 'double precision'),
            ('lon', 'double precision'),
            ('note', 'text'),
            ('source_type', 'text'),
            ('severity', 'double precision'),
            ('status', 'text'),
            ('trust_score', 'double precision'),
            ('provisional_warning', 'boolean'),
            ('confirm_count', 'integer'),
            ('dispute_count', 'integer'),
            ('duplicate_of', 'text'),
            ('submitted_by', 'uuid'),
            ('created_at', 'timestamp with time zone'),
            ('expires_at', 'timestamp with time zone'),
            ('updated_at', 'timestamp with time zone'),
            ('reviewer_id', 'uuid'),
            ('reviewer_note', 'text'),
            ('reviewed_at', 'timestamp with time zone')
        ) AS req(col, expected_type)
        WHERE NOT EXISTS (
            SELECT 1
            FROM information_schema.columns c
            WHERE c.table_schema = 'public'
              AND c.table_name = 'hazard_reports_v2'
              AND c.column_name = req.col
              AND (
                  (req.expected_type = 'geography' AND c.udt_name = 'geography')
                  OR (req.expected_type <> 'geography' AND c.data_type = req.expected_type)
              )
        );
        IF v_missing IS NOT NULL THEN
            RAISE EXCEPTION 'Incompatible existing public.hazard_reports_v2 schema; missing or mismatched columns: %', v_missing;
        END IF;
    END IF;

    IF to_regclass('public.hazard_confirmations') IS NOT NULL THEN
        SELECT array_agg(req.col) INTO v_missing
        FROM (VALUES
            ('id', 'text'),
            ('hazard_id', 'text'),
            ('user_id', 'uuid'),
            ('vote', 'text'),
            ('note', 'text'),
            ('created_at', 'timestamp with time zone')
        ) AS req(col, expected_type)
        WHERE NOT EXISTS (
            SELECT 1
            FROM information_schema.columns c
            WHERE c.table_schema = 'public'
              AND c.table_name = 'hazard_confirmations'
              AND c.column_name = req.col
              AND c.data_type = req.expected_type
        );
        IF v_missing IS NOT NULL THEN
            RAISE EXCEPTION 'Incompatible existing public.hazard_confirmations schema; missing or mismatched columns: %', v_missing;
        END IF;
    END IF;

    IF to_regclass('public.hazard_audit_log') IS NOT NULL THEN
        SELECT array_agg(req.col) INTO v_missing
        FROM (VALUES
            ('id', 'text'),
            ('hazard_id', 'text'),
            ('actor_id', 'uuid'),
            ('action', 'text'),
            ('from_status', 'text'),
            ('to_status', 'text'),
            ('note', 'text'),
            ('created_at', 'timestamp with time zone')
        ) AS req(col, expected_type)
        WHERE NOT EXISTS (
            SELECT 1
            FROM information_schema.columns c
            WHERE c.table_schema = 'public'
              AND c.table_name = 'hazard_audit_log'
              AND c.column_name = req.col
              AND c.data_type = req.expected_type
        );
        IF v_missing IS NOT NULL THEN
            RAISE EXCEPTION 'Incompatible existing public.hazard_audit_log schema; missing or mismatched columns: %', v_missing;
        END IF;
    END IF;
END
$$;

-- 4. Tables (additive only; zero v1 table changes).
-- Privacy & retention note:
--   - `submitted_by` and `hazard_confirmations.user_id` use ON DELETE SET NULL so deleting an auth account
--     anonymizes personal identifiers without silently erasing community safety reports or vote counts.
--   - `hazard_audit_log.hazard_id` uses ON DELETE RESTRICT so audit trails cannot be silently cascade-wiped.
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
    submitted_by        UUID REFERENCES auth.users(id) ON DELETE SET NULL,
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
CREATE INDEX IF NOT EXISTS idx_hazard_v2_submitted_by
    ON public.hazard_reports_v2 (submitted_by) WHERE submitted_by IS NOT NULL;

CREATE TABLE IF NOT EXISTS public.hazard_confirmations (
    id          TEXT PRIMARY KEY,
    hazard_id   TEXT NOT NULL REFERENCES public.hazard_reports_v2(id) ON DELETE CASCADE,
    user_id     UUID REFERENCES auth.users(id) ON DELETE SET NULL,
    vote        TEXT NOT NULL CHECK (vote IN ('confirm','dispute')),
    note        TEXT CHECK (note IS NULL OR char_length(note) <= 240),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_hazard_confirmations_hazard_user UNIQUE (hazard_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_hazard_conf_hazard_id
    ON public.hazard_confirmations (hazard_id);

CREATE TABLE IF NOT EXISTS public.hazard_audit_log (
    id          TEXT PRIMARY KEY,
    hazard_id   TEXT NOT NULL REFERENCES public.hazard_reports_v2(id) ON DELETE RESTRICT,
    actor_id    UUID,
    action      TEXT NOT NULL,
    from_status TEXT,
    to_status   TEXT NOT NULL,
    note        TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_hazard_audit_hazard_id
    ON public.hazard_audit_log (hazard_id, created_at);

-- 5. Sanitized public read view (prevents direct Supabase Data API exposure of private columns).
--    Omits: note, submitted_by, reviewer_id, reviewer_note.
--    Excludes: resolved, expired, and TTL-elapsed rows.
CREATE OR REPLACE VIEW public.hazard_reports_v2_public
WITH (security_barrier = true, security_invoker = false) AS
SELECT
    id,
    type,
    edge_id,
    location,
    lat,
    lon,
    source_type,
    severity,
    status,
    trust_score,
    provisional_warning,
    confirm_count,
    dispute_count,
    duplicate_of,
    created_at,
    expires_at,
    updated_at,
    (status = 'verified') AS verified,
    FALSE AS municipality_confirmed
FROM public.hazard_reports_v2
WHERE status IN ('pending', 'verified', 'disputed')
  AND expires_at > now();

-- 6. SECURITY DEFINER helper: verifies a hazard is active, non-expired, and NOT owned by p_user_id.
--    Bypasses caller RLS visibility so hidden/resolved/expired rows can NEVER bypass self-confirmation checks,
--    and returns only BOOLEAN (never exposes submitted_by).
CREATE OR REPLACE FUNCTION public.is_active_independent_hazard(p_hazard_id TEXT, p_user_id UUID)
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.hazard_reports_v2 h
        WHERE h.id = p_hazard_id
          AND h.status IN ('pending', 'verified', 'disputed')
          AND h.expires_at > now()
          AND h.submitted_by IS DISTINCT FROM p_user_id
    );
$$;

-- 7. Integrity triggers (defense-in-depth even if future grants or direct JWT callers are added).
CREATE OR REPLACE FUNCTION public.enforce_hazard_v2_integrity()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_jwt_role TEXT := COALESCE(current_setting('request.jwt.claim.role', true), '');
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF v_jwt_role IN ('anon', 'authenticated') THEN
            IF NEW.submitted_by IS NULL OR NEW.submitted_by IS DISTINCT FROM auth.uid() THEN
                RAISE EXCEPTION 'Forbidden: submitted_by must match authenticated user.';
            END IF;
            IF NEW.status IS DISTINCT FROM 'pending'
               OR NEW.source_type IS DISTINCT FROM 'authenticated_user'
               OR NEW.trust_score IS DISTINCT FROM 0.36
               OR NEW.provisional_warning IS DISTINCT FROM FALSE
               OR NEW.confirm_count IS DISTINCT FROM 0
               OR NEW.dispute_count IS DISTINCT FROM 0
               OR NEW.duplicate_of IS NOT NULL
               OR NEW.reviewer_id IS NOT NULL
               OR NEW.reviewer_note IS NOT NULL
               OR NEW.reviewed_at IS NOT NULL THEN
                RAISE EXCEPTION 'Forbidden: server-controlled hazard fields cannot be set by client.';
            END IF;
        END IF;
        NEW.updated_at := COALESCE(NEW.updated_at, now());
        RETURN NEW;
    END IF;

    -- TG_OP = 'UPDATE'
    IF v_jwt_role IN ('anon', 'authenticated') THEN
        IF NOT public.has_role(ARRAY['moderator', 'admin']) THEN
            RAISE EXCEPTION 'Forbidden: only moderators or admins may update hazard lifecycle state.';
        END IF;
        IF NEW.id IS DISTINCT FROM OLD.id
           OR NEW.submitted_by IS DISTINCT FROM OLD.submitted_by
           OR NEW.created_at IS DISTINCT FROM OLD.created_at
           OR NEW.source_type IS DISTINCT FROM OLD.source_type
           OR NEW.confirm_count IS DISTINCT FROM OLD.confirm_count
           OR NEW.dispute_count IS DISTINCT FROM OLD.dispute_count THEN
            RAISE EXCEPTION 'Forbidden: immutable provenance and vote count fields cannot be modified directly.';
        END IF;
    END IF;

    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_enforce_hazard_v2_integrity ON public.hazard_reports_v2;
CREATE TRIGGER trg_enforce_hazard_v2_integrity
    BEFORE INSERT OR UPDATE ON public.hazard_reports_v2
    FOR EACH ROW
    EXECUTE FUNCTION public.enforce_hazard_v2_integrity();

-- Enforce independent, active-hazard confirmation even for privileged/service_role writes.
CREATE OR REPLACE FUNCTION public.enforce_independent_hazard_confirmation()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_submitted_by UUID;
    v_status TEXT;
    v_expires_at TIMESTAMPTZ;
BEGIN
    SELECT h.submitted_by, h.status, h.expires_at
      INTO v_submitted_by, v_status, v_expires_at
    FROM public.hazard_reports_v2 h
    WHERE h.id = NEW.hazard_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Hazard % does not exist.', NEW.hazard_id;
    END IF;
    IF v_status IN ('resolved', 'expired') OR v_expires_at <= now() THEN
        RAISE EXCEPTION 'Cannot confirm or dispute inactive/expired hazard %.', NEW.hazard_id;
    END IF;
    IF NEW.user_id IS NOT NULL AND v_submitted_by IS NOT NULL AND v_submitted_by = NEW.user_id THEN
        RAISE EXCEPTION 'Forbidden: reporters cannot confirm or dispute their own hazard report.';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_enforce_independent_hazard_confirmation ON public.hazard_confirmations;
CREATE TRIGGER trg_enforce_independent_hazard_confirmation
    BEFORE INSERT ON public.hazard_confirmations
    FOR EACH ROW
    EXECUTE FUNCTION public.enforce_independent_hazard_confirmation();

-- Append-only protection for hazard_audit_log.
CREATE OR REPLACE FUNCTION public.prevent_hazard_audit_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    RAISE EXCEPTION 'hazard_audit_log is append-only; % is not permitted.', TG_OP;
END;
$$;

DROP TRIGGER IF EXISTS trg_prevent_hazard_audit_mutation ON public.hazard_audit_log;
CREATE TRIGGER trg_prevent_hazard_audit_mutation
    BEFORE UPDATE OR DELETE ON public.hazard_audit_log
    FOR EACH ROW
    EXECUTE FUNCTION public.prevent_hazard_audit_mutation();

-- 8. Row Level Security (RLS) on ALL three base tables.
ALTER TABLE public.hazard_reports_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.hazard_confirmations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.hazard_audit_log ENABLE ROW LEVEL SECURITY;

-- hazard_reports_v2 policies (defense-in-depth behind revoked client grants)
DROP POLICY IF EXISTS hazard_v2_read_active ON public.hazard_reports_v2;
DROP POLICY IF EXISTS hazard_v2_read_mod_only ON public.hazard_reports_v2;
CREATE POLICY hazard_v2_read_mod_only ON public.hazard_reports_v2
    FOR SELECT USING (public.has_role(ARRAY['moderator', 'admin']));

DROP POLICY IF EXISTS hazard_v2_insert_own ON public.hazard_reports_v2;
CREATE POLICY hazard_v2_insert_own ON public.hazard_reports_v2
    FOR INSERT WITH CHECK (
        auth.uid() = submitted_by
        AND status = 'pending'
        AND source_type = 'authenticated_user'
        AND trust_score = 0.36
        AND provisional_warning = FALSE
        AND confirm_count = 0
        AND dispute_count = 0
        AND duplicate_of IS NULL
        AND reviewer_id IS NULL
        AND reviewer_note IS NULL
        AND reviewed_at IS NULL
    );

DROP POLICY IF EXISTS hazard_v2_moderator_update ON public.hazard_reports_v2;
CREATE POLICY hazard_v2_moderator_update ON public.hazard_reports_v2
    FOR UPDATE
    USING (public.has_role(ARRAY['moderator', 'admin']))
    WITH CHECK (public.has_role(ARRAY['moderator', 'admin']));

-- hazard_confirmations policies (uses SECURITY DEFINER helper to prevent RLS visibility bypass)
DROP POLICY IF EXISTS hazard_conf_insert_independent ON public.hazard_confirmations;
CREATE POLICY hazard_conf_insert_independent ON public.hazard_confirmations
    FOR INSERT WITH CHECK (
        auth.uid() = user_id
        AND public.is_active_independent_hazard(hazard_id, auth.uid())
    );

DROP POLICY IF EXISTS hazard_conf_read_own_or_mod ON public.hazard_confirmations;
CREATE POLICY hazard_conf_read_own_or_mod ON public.hazard_confirmations
    FOR SELECT USING (
        auth.uid() = user_id
        OR public.has_role(ARRAY['moderator', 'admin'])
    );

-- hazard_audit_log policies (readable by moderators/admins only; no client INSERT/UPDATE/DELETE)
DROP POLICY IF EXISTS hazard_audit_read_mod ON public.hazard_audit_log;
CREATE POLICY hazard_audit_read_mod ON public.hazard_audit_log
    FOR SELECT USING (public.has_role(ARRAY['moderator', 'admin']));

-- 9. Explicit least-privilege grants for Supabase roles.
--    Backend connects via FastAPI using `postgres` (table owner, rolbypassrls=true) and enforces
--    JWT auth, RBAC, Turnstile, duplicate checks, server-side trust scoring, and PII redaction.
--    Direct PostgREST access via anon / authenticated keys is blocked on all three base tables!
REVOKE ALL ON TABLE public.hazard_reports_v2 FROM PUBLIC, anon, authenticated;
REVOKE ALL ON TABLE public.hazard_confirmations FROM PUBLIC, anon, authenticated;
REVOKE ALL ON TABLE public.hazard_audit_log FROM PUBLIC, anon, authenticated;

GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.hazard_reports_v2 TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.hazard_confirmations TO service_role;
GRANT SELECT, INSERT ON TABLE public.hazard_audit_log TO service_role;

-- Public sanitized view: safe read-only projection for anon, authenticated, and service_role.
REVOKE ALL ON public.hazard_reports_v2_public FROM PUBLIC;
GRANT SELECT ON public.hazard_reports_v2_public TO anon, authenticated, service_role;

-- Helper & trigger function execution privileges.
REVOKE ALL ON FUNCTION public.is_active_independent_hazard(TEXT, UUID) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.is_active_independent_hazard(TEXT, UUID) TO authenticated, service_role;

REVOKE ALL ON FUNCTION public.enforce_hazard_v2_integrity() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.enforce_independent_hazard_confirmation() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.prevent_hazard_audit_mutation() FROM PUBLIC, anon, authenticated;

COMMIT;
