# SafeRoute AI v2.0 — Migration 004 Security Hardening Review

- **Date:** 2026-12-24
- **Migration file:** `backend/migrations/004_hazard_trust_and_verification.sql`
- **Rollback file:** `backend/migrations/004_hazard_trust_and_verification_rollback.sql` (destructive — emergency only)
- **Status:** Hardened and locally verified. **NOT executed against production Supabase.**

---

## 1. Live Production Environment Facts (Read-Only Check)

Zero DDL/DML was executed and no credentials were printed.

- **PostgreSQL version:** `17.12`
- **Backend connection role:** `postgres` (`rolsuper=False`, `rolbypassrls=True`, `rolcreaterole=True`, `rolcanlogin=True`)
- **Role `search_path`:** `public, extensions`
- **Extensions:** `postgis 3.3.7` (schema: **`public`**), `pgcrypto 1.3` (schema: **`extensions`**)
- **Supabase roles present:** `anon`, `authenticated`, `postgres`, `service_role`
- **Prerequisites present:** `auth.users`, `public.user_profiles`, `public.has_role(text[])`
- **Existing `004` tables:** None (`hazard_reports_v2`, `hazard_confirmations`, `hazard_audit_log` are all absent).
- **Direct frontend Supabase table queries:** None (verified across `frontend/src/`; 100% of hazard CRUD goes through FastAPI).

---

## 2. Migration Execution Order & Prerequisites

| Order | Migration | Required Now? | Prerequisites |
| --- | --- | --- | --- |
| 1 | `001_postgis_hazard_reports.sql` | Already applied | `postgis` |
| 2 | `002_users_and_roles.sql` | Already applied | `001`, `auth.users`, `auth.uid()` |
| 3 | **`004_hazard_trust_and_verification.sql`** | **YES (blocks Render startup)** | `001` (`postgis`), `002` (`user_profiles`, `has_role(TEXT[])`), `auth.users` |
| 4 | `003_road_segment_evidence.sql` | Optional (not required for startup) | `001` (`snapshots`, `sources`), `002` (`user_profiles`, `has_role(TEXT[])`) |

Never execute `*_rollback.sql` scripts during normal deployment.

---

## 3. Security Findings in Original `004` & Fixes Applied

| # | Severity | Finding in Original `004` | Fix Applied in Hardened `004` |
| --- | --- | --- | --- |
| 1 | **High** | **Direct Supabase Data API PII exposure:** Missing `REVOKE ALL` + `hazard_v2_read_active` allowed `anon`/`authenticated` PostgREST callers to read `note`, `submitted_by`, `reviewer_id`, `reviewer_note` directly, bypassing FastAPI redaction. | `REVOKE ALL` from `PUBLIC, anon, authenticated` on all 3 base tables. Added `public.hazard_reports_v2_public` view (`security_barrier = true, security_invoker = false`) exposing only sanitized non-PII columns of active, non-expired rows. Base-table `SELECT` RLS policy tightened to moderators/admins only. |
| 2 | **High** | **Server-controlled field tampering via direct JWT:** `hazard_v2_insert_own` did not pin `source_type`, `trust_score`, `provisional_warning`, `duplicate_of`, `reviewer_note`, `reviewed_at`; `hazard_v2_moderator_update` had no explicit `WITH CHECK` or trigger protecting immutable provenance/vote counts. | Tightened `hazard_v2_insert_own`, added explicit `WITH CHECK` to `hazard_v2_moderator_update`, and added `BEFORE INSERT OR UPDATE` trigger `trg_enforce_hazard_v2_integrity` blocking client JWT writes to all server-controlled fields and immutable provenance/vote columns. |
| 3 | **High** | **RLS visibility bypass of self-confirmation check:** `hazard_conf_insert_independent` ran `NOT EXISTS (SELECT 1 FROM public.hazard_reports_v2 ...)` under caller RLS — hidden/resolved/expired rows appeared absent, allowing the check to evaluate to `TRUE`. | Added `SECURITY DEFINER` function `public.is_active_independent_hazard(TEXT, UUID)` (`SET search_path = public, pg_temp`, using `IS DISTINCT FROM` to safely handle anonymized `NULL` `submitted_by`) plus `BEFORE INSERT` trigger `trg_enforce_independent_hazard_confirmation` enforcing active/non-expired & non-self confirmation even for privileged writes. |
| 4 | **Medium** | **Silent cascade wipe of audit logs & safety reports:** `submitted_by` and `hazard_audit_log.hazard_id` used `ON DELETE CASCADE`; deleting a user account could erase community safety reports, confirmations, and audit history. | Changed `submitted_by` and `hazard_confirmations.user_id` to `ON DELETE SET NULL` (anonymizes PII while keeping safety history), changed `hazard_audit_log.hazard_id` to `ON DELETE RESTRICT`, and added append-only trigger `trg_prevent_hazard_audit_mutation` (`BEFORE UPDATE OR DELETE`). |
| 5 | **Medium** | **Non-transactional & non-idempotent:** No `BEGIN/COMMIT`, 6 bare `CREATE POLICY` statements (re-running failed with `already exists`), and no detection of incompatible existing tables. | Wrapped in `BEGIN; ... COMMIT;`, added prerequisite & PostGIS `search_path` checks, added column/type compatibility checks for all 3 tables, and added `DROP POLICY IF EXISTS` / `DROP TRIGGER IF EXISTS` / `CREATE INDEX IF NOT EXISTS`. |
| 6 | **Low** | **Redundant inline role queries:** Policies queried `public.user_profiles` directly instead of reusing `public.has_role(ARRAY['moderator','admin'])`. | Standardized all moderator/admin policies on `public.has_role(ARRAY['moderator','admin'])`. |
| 7 | **Low** | **No index on `hazard_reports_v2.submitted_by`.** | Added partial index `idx_hazard_v2_submitted_by` (`WHERE submitted_by IS NOT NULL`). |

All v1 tables (`snapshots`, `sources`, `hazard_reports`, `moderation_events`, `user_profiles`, `emergency_contacts`, `saved_locations`) and existing user data are untouched.

---

## 4. Explicit Grants & Permissions Matrix

| Object | `PUBLIC` | `anon` | `authenticated` | `service_role` | Backend (`postgres` owner) |
| --- | --- | --- | --- | --- | --- |
| `public.hazard_reports_v2` | None | None | None | `SELECT, INSERT, UPDATE, DELETE` | Full (owner, `rolbypassrls=True`) |
| `public.hazard_confirmations` | None | None | None | `SELECT, INSERT, UPDATE, DELETE` | Full (owner, `rolbypassrls=True`) |
| `public.hazard_audit_log` | None | None | None | `SELECT, INSERT` | Full (`UPDATE`/`DELETE` blocked by trigger) |
| `public.hazard_reports_v2_public` (view) | None | `SELECT` | `SELECT` | `SELECT` | Full (owner) |
| `is_active_independent_hazard(TEXT, UUID)` | None | None | `EXECUTE` | `EXECUTE` | Owner |
| Trigger functions (`enforce_*`, `prevent_*`) | None | None | None | Owner/Trigger only | Owner |

> **Note on Supabase Security Advisor:** `public.hazard_reports_v2_public` intentionally uses `security_barrier = true, security_invoker = false` so `anon` and `authenticated` callers can read sanitized public summaries without having direct access to `public.hazard_reports_v2` or its private columns (`note`, `submitted_by`, `reviewer_id`, `reviewer_note`). Supabase's linter may flag a `security_definer_view` info/warning notice — this is intentional and safe.

---

## 5. Compatibility with `PostgresHazardTrustStore`

Verified against `backend/app/services/hazard_trust.py`:
- All column names and types match (`id`, `type`, `edge_id`, `location`, `lat`, `lon`, `note`, `source_type`, `severity`, `status`, `trust_score`, `provisional_warning`, `confirm_count`, `dispute_count`, `duplicate_of`, `submitted_by`, `created_at`, `expires_at`, `updated_at`, `reviewer_id`, `reviewer_note`, `reviewed_at`).
- `ST_SetSRID(ST_MakePoint(lon, lat), 4326)::geography` and `ST_DWithin` match `postgis 3.3.7` in `public` on `search_path = public, extensions`.
- Backend connects as `postgres` where `request.jwt.claim.role` is `NULL`, so server-side trust scores, provisional warnings, duplicate detection, and moderator updates pass `trg_enforce_hazard_v2_integrity` cleanly.
- `submitted_by` accepting `NULL` (after user account deletion) is already handled safely in `_row_to_dict` and `confirm_or_dispute`.
- `AUTO_RUN_MIGRATIONS=false` and `ENVIRONMENT=production` remain unchanged; no SQLite fallback exists in production.

---

## 6. Actual Test Results (Local Verification Only)

- **Environment:** `backend/.venv312` (`Python 3.12.10`, `pytest-9.2.0`)
- **Static SQL check:**
  - `004_hazard_trust_and_verification.sql`: `dollar_quotes=12 (even=True)`, `parens=(156,156) match=True`, `BEGIN=True`, `COMMIT=True`
  - `004_hazard_trust_and_verification_rollback.sql`: `dollar_quotes=0 (even=True)`, `parens=(4,4) match=True`, `BEGIN=True`, `COMMIT=True`
  - All columns required by `PostgresHazardTrustStore` verified present across all 3 tables.
- **Full pytest suite (`.\.venv312\Scripts\python.exe -m pytest -v --tb=short`):**
  - **`85 passed, 1 warning in 30.99s`** (exit code `0`)
  - New regression tests added in `backend/tests/test_hazard_trust_v2.py`:
    - `test_hazards_v2_api_blocks_server_field_tampering_and_admin_reads` — `PASSED`
    - `test_migration_004_security_hardening_contract` — `PASSED`
    - `test_postgres_hazard_store_compatibility_and_security` — `PASSED`
  - Only warning: upstream `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead.`

> **Testing limitation:** The hardened SQL was **not** executed against a live PostgreSQL instance (production execution awaits your approval, and no local PostgreSQL server is installed). Static syntax checks and mocked `PostgresHazardTrustStore` tests passed, and the migration runs inside `BEGIN; ... COMMIT;` so any unexpected PostgreSQL error rolls back cleanly with zero partial state.

---

## 7. Read-Only Pre-Migration Verification SQL

```sql
SELECT version(), PostGIS_Version();

SELECT to_regclass('auth.users') AS auth_users,
       to_regclass('public.user_profiles') AS user_profiles,
       to_regprocedure('public.has_role(text[])') AS has_role_fn;

SELECT e.extname, n.nspname AS schema_name, e.extversion
FROM pg_extension e
JOIN pg_namespace n ON n.oid = e.extnamespace
WHERE e.extname IN ('postgis', 'pgcrypto');

SELECT to_regclass('public.hazard_reports_v2') AS hazard_reports_v2,
       to_regclass('public.hazard_confirmations') AS hazard_confirmations,
       to_regclass('public.hazard_audit_log') AS hazard_audit_log;
```

---

## 8. Read-Only Post-Migration Verification SQL

```sql
-- 1. Tables & RLS enabled
SELECT c.relname AS table_name, c.relrowsecurity AS rls_enabled
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN ('hazard_reports_v2', 'hazard_confirmations', 'hazard_audit_log')
ORDER BY c.relname;

-- 2. Confirm anon/authenticated have ZERO privileges on base tables and SELECT on safe view
SELECT table_name, grantee, privilege_type
FROM information_schema.role_table_grants
WHERE table_schema = 'public'
  AND table_name IN ('hazard_reports_v2', 'hazard_confirmations', 'hazard_audit_log', 'hazard_reports_v2_public')
  AND grantee IN ('anon', 'authenticated', 'service_role')
ORDER BY table_name, grantee, privilege_type;

-- 3. Confirm all 6 RLS policies & 3 triggers
SELECT tablename, policyname, cmd
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename IN ('hazard_reports_v2', 'hazard_confirmations', 'hazard_audit_log')
ORDER BY tablename, policyname;

SELECT event_object_table AS table_name, trigger_name, event_manipulation
FROM information_schema.triggers
WHERE trigger_schema = 'public'
  AND event_object_table IN ('hazard_reports_v2', 'hazard_confirmations', 'hazard_audit_log')
ORDER BY table_name, trigger_name;

-- 4. Confirm PostGIS geography & v1 data preservation
SELECT ST_DWithin(
    ST_SetSRID(ST_MakePoint(75.3118, 19.9016), 4326)::geography,
    ST_SetSRID(ST_MakePoint(75.3120, 19.9016), 4326)::geography,
    50.0
) AS st_dwithin_ok;

SELECT
    (SELECT COUNT(*) FROM public.user_profiles) AS v1_user_profiles,
    (SELECT COUNT(*) FROM public.hazard_reports) AS v1_hazard_reports,
    (SELECT COUNT(*) FROM public.hazard_reports_v2) AS v2_hazard_reports,
    (SELECT COUNT(*) FROM public.hazard_reports_v2_public) AS v2_public_view;

-- 5. Confirm view omits private columns
SELECT column_name
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name = 'hazard_reports_v2_public'
ORDER BY ordinal_position;
```

---

## 9. Modified Files

- `backend/migrations/004_hazard_trust_and_verification.sql`
- `backend/migrations/004_hazard_trust_and_verification_rollback.sql`
- `backend/tests/test_hazard_trust_v2.py`
- `docs/MIGRATION_004_REVIEW.md`

---

## 10. Remaining Blockers & Next Steps

1. **Approve and run `backend/migrations/004_hazard_trust_and_verification.sql`** once in the Supabase SQL Editor (copy full contents; runs atomically inside `BEGIN; ... COMMIT;`).
2. **Run the §8 post-migration verification SQL** and confirm `rls_enabled=true`, zero `anon`/`authenticated` base-table grants, `st_dwithin_ok=true`, and intact v1 counts.
3. **Redeploy / restart Render** (keeping `AUTO_RUN_MIGRATIONS=false` and `ENVIRONMENT=production`); expect `Using persistent PostgresHazardTrustStore (migration 004 active).` and HTTP `200 OK` on `/api/v1/health`.
4. **Optional:** Apply `003_road_segment_evidence.sql` later when evidence persistence is wired.
