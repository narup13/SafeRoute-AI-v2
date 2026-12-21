-- SafeRoute AI Migration 002 ROLLBACK (USE ONLY FOR EMERGENCY ROLLBACK!)
-- WARNING: Dropping emergency_contacts, saved_locations, and user_profiles permanently deletes user profile data.
-- Take a full database backup before executing this script.

BEGIN;

DROP POLICY IF EXISTS sources_admin_write ON public.sources;
DROP POLICY IF EXISTS sources_public_read ON public.sources;
DROP POLICY IF EXISTS snapshots_admin_write ON public.snapshots;
DROP POLICY IF EXISTS snapshots_public_read ON public.snapshots;
DROP POLICY IF EXISTS moderation_events_mod_insert ON public.moderation_events;
DROP POLICY IF EXISTS moderation_events_mod_select ON public.moderation_events;
DROP POLICY IF EXISTS hazard_reports_update_mod ON public.hazard_reports;
DROP POLICY IF EXISTS hazard_reports_select_own_or_mod ON public.hazard_reports;
DROP POLICY IF EXISTS hazard_reports_insert_any ON public.hazard_reports;
DROP POLICY IF EXISTS saved_locations_owner_all ON public.saved_locations;
DROP POLICY IF EXISTS emergency_contacts_owner_all ON public.emergency_contacts;
DROP POLICY IF EXISTS user_profiles_update_own ON public.user_profiles;
DROP POLICY IF EXISTS user_profiles_select_own ON public.user_profiles;

ALTER TABLE public.user_profiles DISABLE ROW LEVEL SECURITY;
ALTER TABLE public.emergency_contacts DISABLE ROW LEVEL SECURITY;
ALTER TABLE public.saved_locations DISABLE ROW LEVEL SECURITY;
ALTER TABLE public.hazard_reports DISABLE ROW LEVEL SECURITY;
ALTER TABLE public.moderation_events DISABLE ROW LEVEL SECURITY;
ALTER TABLE public.snapshots DISABLE ROW LEVEL SECURITY;
ALTER TABLE public.sources DISABLE ROW LEVEL SECURITY;

DROP TRIGGER IF EXISTS trg_prevent_role_self_escalation ON public.user_profiles;
DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
DROP FUNCTION IF EXISTS public.prevent_role_self_escalation();
DROP FUNCTION IF EXISTS public.handle_new_auth_user();
DROP FUNCTION IF EXISTS public.has_role(TEXT[]);

DROP INDEX IF EXISTS idx_hazard_reports_submitted_by;
ALTER TABLE public.moderation_events DROP COLUMN IF EXISTS reviewer_id;
ALTER TABLE public.hazard_reports DROP COLUMN IF EXISTS submitted_by;

DROP TABLE IF EXISTS public.saved_locations;
DROP TABLE IF EXISTS public.emergency_contacts;
DROP TABLE IF EXISTS public.user_profiles;

COMMIT;
