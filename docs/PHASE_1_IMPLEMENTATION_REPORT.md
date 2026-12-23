# SafeRoute AI v2.0 — Phase 1 Implementation Report

**Branch:** `feature/v2-evidence-aware-routing`  
**Date:** 22 December 2026  
**Prerequisite Reviewed:** `docs/research/SafeRoute_AI_Competitor_Research.docx` (extracted and read in full via Python XML inspection).

---

## 1. Strategic Takeaways from Competitor Research DOCX
- **PRAVITH10:** Uses pickle graph cache, approximates hazard distance in degrees, defaults missing CSVs to empty datasets, and drops timestamps. → SafeRoute AI uses immutable JSON snapshots, metric Haversine/projected distances, explicit source freshness/expiry, and hard exclusion of confirmed closures.
- **Avinash:** Randomly generates synthetic crime incidents and lighting estimates; README formula differs from code. → SafeRoute AI never fabricates risk data and keeps scoring deterministic and documented.
- **Priyank:** Computes length-shortest path first and annotates risk afterward; uses a single test image for CV. → SafeRoute AI optimizes composite CARRE cost *during* Bidirectional A\* path search and leaves missing tags as `None` / unobserved (`q=0`).
- **Positioning & Hypotheses (H1–H4):** Evidence-aware mobility risk decision support for data-scarce Indian roads — prioritizing provenance, uncertainty visibility, independent corroboration, expiry, and mode-specific routing.

---

## 2. Task-by-Task Completion Status

| Task | Status | Summary |
| --- | --- | --- |
| **Task 1: Environment configuration (`load_dotenv`)** | **Completed** | Added `load_dotenv(dotenv_path=ROOT_DIR / ".env", override=False)` in `backend/app/config.py` before `Settings` initializes. Added explicit `python-dotenv>=1.0.0` to `backend/requirements.txt`. Verified loading from both `backend/` and repo root with OS env precedence intact. |
| **Task 2: Supabase database compatibility** | **Completed & Live-Verified** | Updated `PostgresPostGISDatabase` in `backend/app/data/db.py` to detect `auth.users` (`to_regclass('auth.users') IS NOT NULL`) — runs `001` + `002` on Supabase Postgres, runs `001` only with explicit warning on generic Postgres/Neon. Added `AUTO_RUN_MIGRATIONS` flag. `create_database()` fails fast with no silent fallback. **Live verified 2026-12-23:** `SELECT 1` returned `1`, PostGIS `3.3`, all 7 v1/auth tables exist with RLS enabled, and `user_profiles` has `1` preserved row. |
| **Task 3: Preserve OpenStreetMap attributes** | **Completed** | Updated `backend/app/data/loader.py` (`PRESERVED_OSM_TAGS`) and `scripts/prepare_graph.py` to preserve all 12 tags (`highway`, `surface`, `smoothness`, `lit`, `maxspeed`, `lanes`, `sidewalk`, `incline`, `access`, `oneway`, `bridge`, `tunnel`). Missing tags strictly remain `None`. |
| **Task 4: Break-glass security** | **Completed** | Added `ENABLE_BREAK_GLASS_KEY=false` default in `backend/app/config.py`. `backend/app/auth.py` rejects `MODERATOR_API_KEY` unless explicitly enabled and logs a `SECURITY AUDIT` warning on every use. `ModeratorModal.jsx` collapses manual emergency input behind an explicit toggle. |
| **Task 5: Cloudflare Turnstile** | **Completed (Awaiting live keys)** | Created `backend/app/services/turnstile.py` with official test-key rejection in `production` (`503 BOT_CHECK_MISCONFIGURED`), single-use SHA-256 replay cache (`403 BOT_CHECK_REPLAYED`), missing/invalid/expired/outage handling. Created `frontend/src/components/TurnstileWidget.jsx` wired into both `ReportForm.jsx` (fastAPI Siteverify, single-use reset) and `AuthContext.jsx`/`AuthModal.jsx` (Supabase native `captchaToken`). |

---

## 3. Live Recovery Verification (2026-12-23) & Remaining Unresolved Items
1. **Supabase PostgreSQL + PostGIS — RESOLVED & VERIFIED:**
   - Session pooler `aws-1-eu-west-1.pooler.supabase.com:5432` connected cleanly: `SELECT 1` → `1`, PostGIS `3.3 USE_GEOS=1 USE_PROJ=1 USE_STATS=1`.
   - Verified tables present: `user_profiles` (RLS `True`, `1` row), `emergency_contacts` (RLS `True`, `0` rows), `saved_locations` (RLS `True`, `0` rows), `hazard_reports` (RLS `True`, `0` rows), `moderation_events` (RLS `True`, `0` rows), `snapshots`, `sources`.
   - Additive v2 migration previews (`003_road_segment_evidence.sql`, `004_hazard_trust_and_verification.sql`) are **not** executed yet (awaiting approval).
2. **Untracked `.env.txt` file in repo root — ACTION REQUIRED:**
   - `git status` shows untracked `?? .env.txt` (not covered by `.gitignore`'s `.env` rule). Delete or move it out of the repo immediately so credentials cannot be accidentally committed.
3. **Legacy keys still present in local env files (mitigated in code, remove to finish rotation):**
   - Root `.env`: `LEGACY_JWT_SECRET_SET: True` (safely ignored because `ALLOW_LEGACY_HS256_JWT=False`; forged `HS256` rejected with `401 INVALID_TOKEN_ALG`). Remove `SUPABASE_JWT_SECRET` completely after revoking it in Supabase Dashboard.
   - Root `.env`: `PUB_KEY_SET: False`, `SEC_KEY_SET: False`; `frontend/.env`: still uses `VITE_SUPABASE_ANON_KEY`. Migrate to `VITE_SUPABASE_PUBLISHABLE_KEY` (`sb_publishable_...`) and revoke legacy keys once migrated.
4. **Cloudflare Turnstile keys not yet set:**
   - `TURNSTILE_SECRET_KEY` and `VITE_TURNSTILE_SITE_KEY` remain unset locally. Configure free production Cloudflare Turnstile keys before public launch.
5. **Live backend & frontend verified (`2026-12-23`):**
   - `http://127.0.0.1:8000/api/v1/health` → `200 ok observed (9634 nodes, 25185 edges)`
   - `http://localhost:5173/api/v1/facilities` → `200` (`20` real OSM hospitals/police via Nominatim; infinite retry loop fixed in `e73d122`).
   - `http://localhost:5173/api/v1/routes/compare` & `/api/v2/routes/plan` → `200 OK`.
   - `http://localhost:5173/api/v1/me` → `401` (unauth), `401 INVALID_TOKEN_ALG` (forged HS256); `/api/v1/admin/reports` → `401` (unauth).

---

**Stop Gate:** Remaining Phase 1 recovery verification is complete. **Stopped and awaiting your explicit approval before executing any further database migrations or advancing.** *(Note: v2.0 Phases 1–6 code is already committed on `feature/v2-evidence-aware-routing`.)*
