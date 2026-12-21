-- SafeRoute AI Migration 002: Users, RBAC Roles, Personal Data Tables & Strict RLS (Supabase PostgreSQL)
-- Prerequisite: Run 001_postgis_hazard_reports.sql first.
-- Safe & idempotent: contains NO destructive DROP TABLE statements.
-- Review carefully before running in the Supabase SQL Editor.

BEGIN;

-- 1. User profiles linked 1:1 with Supabase auth.users
CREATE TABLE IF NOT EXISTS public.user_profiles (
    id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    display_name TEXT CHECK (display_name IS NULL OR char_length(display_name) <= 80),
    role TEXT NOT NULL DEFAULT 'user'
        CHECK (role IN ('user', 'moderator', 'admin')),
    preferred_mode TEXT NOT NULL DEFAULT 'drive'
        CHECK (preferred_mode IN ('drive', 'two_wheeler', 'walk')),
    preferred_lang TEXT NOT NULL DEFAULT 'en'
        CHECK (preferred_lang IN ('en', 'mr', 'hi')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Personal Emergency Contacts (strict owner-only RLS; never exposed to guests or admins)
CREATE TABLE IF NOT EXISTS public.emergency_contacts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.user_profiles(id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 80),
    phone TEXT NOT NULL CHECK (char_length(phone) BETWEEN 6 AND 24),
    relationship TEXT CHECK (relationship IS NULL OR char_length(relationship) <= 40),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_emergency_contacts_user ON public.emergency_contacts (user_id);

-- 3. Personal Saved Locations (strict owner-only RLS)
CREATE TABLE IF NOT EXISTS public.saved_locations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.user_profiles(id) ON DELETE CASCADE,
    label TEXT NOT NULL CHECK (char_length(label) BETWEEN 1 AND 80),
    lat DOUBLE PRECISION NOT NULL CHECK (lat BETWEEN -90 AND 90),
    lon DOUBLE PRECISION NOT NULL CHECK (lon BETWEEN -180 AND 180),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_saved_locations_user ON public.saved_locations (user_id);

-- 4. Additive attribution columns on existing Phase 1/2 tables (nullable so guests keep working)
ALTER TABLE public.hazard_reports
    ADD COLUMN IF NOT EXISTS submitted_by UUID REFERENCES public.user_profiles(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_hazard_reports_submitted_by
    ON public.hazard_reports (submitted_by, created_at DESC);

ALTER TABLE public.moderation_events
    ADD COLUMN IF NOT EXISTS reviewer_id UUID REFERENCES public.user_profiles(id) ON DELETE SET NULL;

-- 5. Helper function checking role safely (SECURITY DEFINER prevents RLS recursion)
CREATE OR REPLACE FUNCTION public.has_role(allowed_roles TEXT[])
RETURNS BOOLEAN
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.user_profiles
        WHERE id = auth.uid()
          AND role = ANY(allowed_roles)
    );
$$;

-- 6. Automatically provision user_profiles on signup — ALWAYS assigns 'user' (ignores client metadata!)
CREATE OR REPLACE FUNCTION public.handle_new_auth_user()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    INSERT INTO public.user_profiles (id, display_name, role)
    VALUES (
        NEW.id,
        LEFT(COALESCE(NEW.raw_user_meta_data ->> 'display_name', split_part(NEW.email, '@', 1)), 80),
        'user'
    )
    ON CONFLICT (id) DO NOTHING;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW
    EXECUTE FUNCTION public.handle_new_auth_user();

-- 7. Anti-privilege-escalation trigger: non-service-role/non-admin callers CANNOT change role
CREATE OR REPLACE FUNCTION public.prevent_role_self_escalation()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public
AS $$
BEGIN
    IF NEW.role IS DISTINCT FROM OLD.role THEN
        -- Allow direct SQL editor / service_role (where auth.role() is 'service_role' or NULL)
        IF current_setting('request.jwt.claim.role', true) = 'authenticated' THEN
            IF NOT public.has_role(ARRAY['admin']) THEN
                RAISE EXCEPTION 'Forbidden: users cannot modify their own role.';
            END IF;
        END IF;
    END IF;
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_prevent_role_self_escalation ON public.user_profiles;
CREATE TRIGGER trg_prevent_role_self_escalation
    BEFORE UPDATE ON public.user_profiles
    FOR EACH ROW
    EXECUTE FUNCTION public.prevent_role_self_escalation();

-- 8. Enable Row Level Security (RLS) on ALL public application tables
ALTER TABLE public.user_profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.emergency_contacts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.saved_locations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.hazard_reports ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.moderation_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.snapshots ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.sources ENABLE ROW LEVEL SECURITY;

-- Policies: user_profiles
DROP POLICY IF EXISTS user_profiles_select_own ON public.user_profiles;
CREATE POLICY user_profiles_select_own ON public.user_profiles
    FOR SELECT USING (id = auth.uid() OR public.has_role(ARRAY['admin']));

DROP POLICY IF EXISTS user_profiles_update_own ON public.user_profiles;
CREATE POLICY user_profiles_update_own ON public.user_profiles
    FOR UPDATE USING (id = auth.uid())
    WITH CHECK (id = auth.uid() AND role = (SELECT up.role FROM public.user_profiles up WHERE up.id = auth.uid()));

-- Policies: emergency_contacts (STRICT owner-only — not even admin!)
DROP POLICY IF EXISTS emergency_contacts_owner_all ON public.emergency_contacts;
CREATE POLICY emergency_contacts_owner_all ON public.emergency_contacts
    FOR ALL USING (user_id = auth.uid())
    WITH CHECK (user_id = auth.uid());

-- Policies: saved_locations (STRICT owner-only)
DROP POLICY IF EXISTS saved_locations_owner_all ON public.saved_locations;
CREATE POLICY saved_locations_owner_all ON public.saved_locations
    FOR ALL USING (user_id = auth.uid())
    WITH CHECK (user_id = auth.uid());

-- Policies: hazard_reports
DROP POLICY IF EXISTS hazard_reports_insert_any ON public.hazard_reports;
CREATE POLICY hazard_reports_insert_any ON public.hazard_reports
    FOR INSERT WITH CHECK (
        submitted_by IS NULL OR submitted_by = auth.uid()
    );

DROP POLICY IF EXISTS hazard_reports_select_own_or_mod ON public.hazard_reports;
CREATE POLICY hazard_reports_select_own_or_mod ON public.hazard_reports
    FOR SELECT USING (
        submitted_by = auth.uid() OR public.has_role(ARRAY['moderator', 'admin'])
    );

DROP POLICY IF EXISTS hazard_reports_update_mod ON public.hazard_reports;
CREATE POLICY hazard_reports_update_mod ON public.hazard_reports
    FOR UPDATE USING (public.has_role(ARRAY['moderator', 'admin']))
    WITH CHECK (public.has_role(ARRAY['moderator', 'admin']));

-- Policies: moderation_events (moderator/admin only)
DROP POLICY IF EXISTS moderation_events_mod_select ON public.moderation_events;
CREATE POLICY moderation_events_mod_select ON public.moderation_events
    FOR SELECT USING (public.has_role(ARRAY['moderator', 'admin']));

DROP POLICY IF EXISTS moderation_events_mod_insert ON public.moderation_events;
CREATE POLICY moderation_events_mod_insert ON public.moderation_events
    FOR INSERT WITH CHECK (public.has_role(ARRAY['moderator', 'admin']));

-- Policies: snapshots & sources (public read, admin write)
DROP POLICY IF EXISTS snapshots_public_read ON public.snapshots;
CREATE POLICY snapshots_public_read ON public.snapshots
    FOR SELECT USING (true);

DROP POLICY IF EXISTS snapshots_admin_write ON public.snapshots;
CREATE POLICY snapshots_admin_write ON public.snapshots
    FOR ALL USING (public.has_role(ARRAY['admin']))
    WITH CHECK (public.has_role(ARRAY['admin']));

DROP POLICY IF EXISTS sources_public_read ON public.sources;
CREATE POLICY sources_public_read ON public.sources
    FOR SELECT USING (true);

DROP POLICY IF EXISTS sources_admin_write ON public.sources;
CREATE POLICY sources_admin_write ON public.sources
    FOR ALL USING (public.has_role(ARRAY['admin']))
    WITH CHECK (public.has_role(ARRAY['admin']));

COMMIT;

-- Bootstrap your FIRST admin manually (never expose a public endpoint for this!):
-- UPDATE public.user_profiles SET role = 'admin' WHERE id = '<your-supabase-auth-user-uuid>';
