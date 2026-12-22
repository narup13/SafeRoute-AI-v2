-- SafeRoute AI Migration 003 ROLLBACK (EMERGENCY ONLY — BACK UP DB FIRST)
BEGIN;

DROP POLICY IF EXISTS rse_admin_delete ON public.road_segment_evidence;
DROP POLICY IF EXISTS rse_mod_update ON public.road_segment_evidence;
DROP POLICY IF EXISTS rse_mod_insert ON public.road_segment_evidence;
DROP POLICY IF EXISTS rse_public_read ON public.road_segment_evidence;

ALTER TABLE IF EXISTS public.road_segment_evidence DISABLE ROW LEVEL SECURITY;
DROP TABLE IF EXISTS public.road_segment_evidence;

COMMIT;
