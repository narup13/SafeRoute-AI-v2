# Persistent V2 Hazard Reports — Migration & Architecture Report

**Date:** 2026-12-23  
**Migration File (PREVIEW ONLY — NOT EXECUTED):** `backend/migrations/004_hazard_trust_and_verification.sql`  
**Rollback File:** `backend/migrations/004_hazard_trust_and_verification_rollback.sql`

---

## 1. Implementation Summary
- Added **`PostgresHazardTrustStore`** to [hazard_trust.py](file:///d:/SafeRouteAI/backend/app/services/hazard_trust.py) mirroring every operation of `SQLiteHazardTrustStore`:
  - PostGIS **`GEOGRAPHY(Point, 4326)` + `ST_DWithin`** geospatial duplicate detection (`150 m` radius, `48 h` window).
  - Transactional row-level locking (`FOR UPDATE`) on `confirm_or_dispute` and `transition_status`.
  - Enforces `UNIQUE(hazard_id, user_id)`, blocks self-confirmation (`403`), blocks repeated confirmation (`409`), enforces terminal states (`resolved`, `expired` → `409`), auto-transitions to `disputed` on conflicting votes, recomputes server-side `trust_score`, and appends every change to `public.hazard_audit_log`.
- Added **`create_hazard_store()`** factory wired into [main.py](file:///d:/SafeRouteAI/backend/app/main.py):
  - When `public.hazard_reports_v2` exists in PostgreSQL → uses persistent **`PostgresHazardTrustStore`**.
  - When `ENVIRONMENT=production` and either `DATABASE_URL` is missing OR migration `004` has not been applied → **fails fast with `RuntimeError`** (never silently falls back to ephemeral `/tmp/saferoute.sqlite`!).
  - When `ENVIRONMENT=development` and migration `004` is not yet applied → logs a clear `WARNING` and uses local SQLite so local dev remains usable until approval.

## 2. Schema, Constraints & RLS Compatibility Check
- **Preserves existing v1 data:** Migration `004` is purely additive (`public.hazard_reports_v2`, `public.hazard_confirmations`, `public.hazard_audit_log`). Existing `hazard_reports`, `moderation_events`, `user_profiles`, `emergency_contacts`, and `saved_locations` tables are untouched.
- **Constraints:** `CHECK` on `type`, `status`, `severity` `[0,1]`, `trust_score` `[0,1]`, `lat` `[-90,90]`, `lon` `[-180,180]`, `vote`, `chk_hazard_has_location`, and `UNIQUE(hazard_id, user_id)`.
- **Indexes:** `idx_hazard_v2_status_expires`, `idx_hazard_v2_edge_id`, `idx_hazard_v2_location_gist` (`GIST`), `idx_hazard_conf_hazard_id`, `idx_hazard_audit_hazard_id`.
- **RLS policies:** enabled on all 3 tables — public reads active summaries only; authenticated users insert only their own `pending` reports (`confirm_count=0`, `reviewer_id IS NULL`) and can confirm/dispute **only other users' reports**; updates and audit-log reads restricted to `moderator`/`admin`.

## 3. Exact SQL Migration Instructions (For Your Review & Approval)
> **DO NOT run without reviewing.** I have **not** executed this against your Supabase database.

1. Open **Supabase Dashboard → SQL Editor → New query**.
2. Paste the contents of [`backend/migrations/004_hazard_trust_and_verification.sql`](file:///d:/SafeRouteAI/backend/migrations/004_hazard_trust_and_verification.sql) and run it.
3. *(Optional, for Phase 1 evidence table)* Also review and run [`backend/migrations/003_road_segment_evidence.sql`](file:///d:/SafeRouteAI/backend/migrations/003_road_segment_evidence.sql).
4. Verify in SQL Editor:
   ```sql
   SELECT tablename, rowsecurity
   FROM pg_tables
   WHERE schemaname = 'public'
     AND tablename IN ('hazard_reports_v2', 'hazard_confirmations', 'hazard_audit_log');
   ```
   Expected: 3 rows, all `rowsecurity = true`.
5. **Rollback (only if ever needed):** execute [`backend/migrations/004_hazard_trust_and_verification_rollback.sql`](file:///d:/SafeRouteAI/backend/migrations/004_hazard_trust_and_verification_rollback.sql).

## 4. Note on Current Supabase Status
- Migration `004` is **not yet applied** on your Supabase DB (awaiting your approval).
- Therefore, Render Free (`ENVIRONMENT=production`) will intentionally refuse to boot until migration `004` is executed — guaranteeing zero silent data loss on ephemeral storage.
