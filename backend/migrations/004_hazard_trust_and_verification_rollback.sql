-- Rollback for Migration 004: Hazard Trust & Verification Lifecycle
-- DESTRUCTIVE — EMERGENCY USE ONLY. Take a full database backup before running!
BEGIN;

DROP VIEW IF EXISTS public.hazard_reports_v2_public;

DROP POLICY IF EXISTS hazard_audit_read_mod ON public.hazard_audit_log;
DROP POLICY IF EXISTS hazard_conf_read_own_or_mod ON public.hazard_confirmations;
DROP POLICY IF EXISTS hazard_conf_insert_independent ON public.hazard_confirmations;
DROP POLICY IF EXISTS hazard_v2_moderator_update ON public.hazard_reports_v2;
DROP POLICY IF EXISTS hazard_v2_insert_own ON public.hazard_reports_v2;
DROP POLICY IF EXISTS hazard_v2_read_mod_only ON public.hazard_reports_v2;
DROP POLICY IF EXISTS hazard_v2_read_active ON public.hazard_reports_v2;

DROP TRIGGER IF EXISTS trg_prevent_hazard_audit_mutation ON public.hazard_audit_log;
DROP TRIGGER IF EXISTS trg_enforce_independent_hazard_confirmation ON public.hazard_confirmations;
DROP TRIGGER IF EXISTS trg_enforce_hazard_v2_integrity ON public.hazard_reports_v2;

DROP FUNCTION IF EXISTS public.prevent_hazard_audit_mutation();
DROP FUNCTION IF EXISTS public.enforce_independent_hazard_confirmation();
DROP FUNCTION IF EXISTS public.enforce_hazard_v2_integrity();
DROP FUNCTION IF EXISTS public.is_active_independent_hazard(TEXT, UUID);

DROP TABLE IF EXISTS public.hazard_audit_log CASCADE;
DROP TABLE IF EXISTS public.hazard_confirmations CASCADE;
DROP TABLE IF EXISTS public.hazard_reports_v2 CASCADE;

COMMIT;
