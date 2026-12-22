-- SafeRoute AI Migration 003 (PREVIEW ONLY — DO NOT EXECUTE WITHOUT REVIEW)
-- Additive migration for multi-source, provenance-tracked road-segment evidence.
-- Preserves all existing 001/002 tables, Supabase auth triggers, and RLS policies.

BEGIN;

CREATE TABLE IF NOT EXISTS public.road_segment_evidence (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    snapshot_id TEXT NOT NULL REFERENCES public.snapshots(id) ON DELETE CASCADE,
    edge_id TEXT NOT NULL,
    factor TEXT NOT NULL CHECK (
        factor IN ('accident_history', 'road_surface', 'lighting', 'weather', 'flooding', 'obstruction')
    ),
    normalized_value DOUBLE PRECISION NOT NULL CHECK (normalized_value BETWEEN 0 AND 1),
    evidence_type TEXT NOT NULL CHECK (
        evidence_type IN (
            'official_verified',
            'moderator_verified_audit',
            'osm_tag',
            'regional_weather',
            'community_unverified',
            'structural_prior',
            'synthetic_fixture'
        )
    ),
    source_id TEXT NOT NULL REFERENCES public.sources(id) ON DELETE RESTRICT,
    reliability DOUBLE PRECISION CHECK (reliability IS NULL OR (reliability BETWEEN 0 AND 1)),
    is_synthetic BOOLEAN NOT NULL DEFAULT FALSE,
    observed_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ,
    spatial_match_m DOUBLE PRECISION CHECK (spatial_match_m IS NULL OR spatial_match_m >= 0),
    submitted_by UUID REFERENCES public.user_profiles(id) ON DELETE SET NULL,
    reviewed_by UUID REFERENCES public.user_profiles(id) ON DELETE SET NULL,
    note TEXT CHECK (note IS NULL OR char_length(note) <= 320),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_rse_snapshot_edge_factor
    ON public.road_segment_evidence (snapshot_id, edge_id, factor);

CREATE INDEX IF NOT EXISTS idx_rse_observed_at
    ON public.road_segment_evidence (observed_at DESC);

CREATE INDEX IF NOT EXISTS idx_rse_type_synthetic
    ON public.road_segment_evidence (evidence_type, is_synthetic);

-- Row Level Security: public read for non-PII verified evidence; moderator/admin write
ALTER TABLE public.road_segment_evidence ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rse_public_read ON public.road_segment_evidence;
CREATE POLICY rse_public_read ON public.road_segment_evidence
    FOR SELECT USING (
        evidence_type <> 'community_unverified'
        OR submitted_by = auth.uid()
        OR public.has_role(ARRAY['moderator', 'admin'])
    );

DROP POLICY IF EXISTS rse_mod_insert ON public.road_segment_evidence;
CREATE POLICY rse_mod_insert ON public.road_segment_evidence
    FOR INSERT WITH CHECK (public.has_role(ARRAY['moderator', 'admin']));

DROP POLICY IF EXISTS rse_mod_update ON public.road_segment_evidence;
CREATE POLICY rse_mod_update ON public.road_segment_evidence
    FOR UPDATE USING (public.has_role(ARRAY['moderator', 'admin']))
    WITH CHECK (public.has_role(ARRAY['moderator', 'admin']));

DROP POLICY IF EXISTS rse_admin_delete ON public.road_segment_evidence;
CREATE POLICY rse_admin_delete ON public.road_segment_evidence
    FOR DELETE USING (public.has_role(ARRAY['admin']));

COMMIT;
