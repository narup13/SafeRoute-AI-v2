-- Rollback for Migration 004: Hazard Trust & Verification Lifecycle
DROP TABLE IF EXISTS public.hazard_audit_log CASCADE;
DROP TABLE IF EXISTS public.hazard_confirmations CASCADE;
DROP TABLE IF EXISTS public.hazard_reports_v2 CASCADE;
