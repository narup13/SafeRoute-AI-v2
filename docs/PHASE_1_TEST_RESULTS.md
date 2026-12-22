# SafeRoute AI v2.0 — Phase 1 Test Results

**Branch:** `feature/v2-evidence-aware-routing`  
**Date:** 22 December 2026  
**Environment:** Windows, Python `3.15.3` (`backend/.venv`), Node / Vite `v6.4.6`.

---

## 1. Automated Backend Suite (`pytest -v`)
- **Command:** `.\.venv\Scripts\python.exe -m pytest -v` (in `d:\SafeRouteAI\backend`)
- **Result:** **`40 passed, 1 warning in 17.43s`** (exit code `0`)
  - Includes 5 new tests in `backend/tests/test_v2_phase1.py`:
    1. `test_dotenv_preserves_os_env_precedence` — **PASSED**
    2. `test_create_database_does_not_silently_fallback_on_failure` — **PASSED**
    3. `test_loader_preserves_all_12_osm_tags_with_missing_as_none` — **PASSED**
    4. `test_break_glass_key_disabled_by_default_and_rejected` — **PASSED**
    5. `test_turnstile_replay_expired_and_prod_test_key_guard` — **PASSED**
  - Existing 35 regression tests (CARRE, routing, API, Phase 1–4, hardening, RBAC/isolation, real `ES256`/`RS256` JWKS) — **ALL PASSED**
  - Harmless warning: `StarletteDeprecationWarning` regarding `httpx` in `starlette.testclient`.

## 2. Frontend Production Build (`npm run build`)
- **Command:** `npm run build` (in `d:\SafeRouteAI\frontend`)
- **Result:** **Succeeded in `2.80s`** (exit code `0`)
  - `dist/index.html`: `0.79 kB` (gzip `0.45 kB`)
  - `dist/assets/index-lx8Nho3F.css`: `27.79 kB` (gzip `9.17 kB`)
  - `dist/assets/index-DArhbrAs.js`: `685.45 kB` (gzip `198.88 kB`)
  - Non-blocking advisory: Vite chunk > 500 kB due to bundled `@supabase/supabase-js`.

## 3. Environment Configuration Verification (No Secrets Printed)
- From `backend/`: `env_exists= True`, `db_url_set= True`, `supa_url_set= True`, `break_glass= False`, `auto_mig= True`
- From repo root: `db_url_set= True`, `supa_url_set= True`, `break_glass= False`

## 4. Live External Integration Probes
| Check | Result | Notes |
| --- | --- | --- |
| **Supabase JWKS endpoint** | **PASSED (`HTTP 200`)** | `KEYS_COUNT: 1`, `ALGS: ['ES256']` |
| **Supabase PostgreSQL `SELECT 1`** | **FAILED (`OperationalError`)** | libpq parsed `@@aws-1-eu-west-1.pooler.supabase.com` — password in local `.env` needs URL-encoding (`@` → `%40`). |
| **Live Turnstile Siteverify** | **NOT RUN (keys unset)** | Verified with mocked responses covering valid, replay (`403`), expired (`403`), missing (`403`), and prod test-key block (`503`). |
| **Live Frontend + Backend Startup (post-Phase 1)** | **NOT RE-STARTED** | Build verified; user should restart via `.\start_dev.ps1` after fixing `DATABASE_URL`. |
| **Live Supabase Registration / Login** | **PENDING DB URL FIX** | Blocked from full backend DB persistence check until `DATABASE_URL` `@` is URL-encoded. |

## 5. Never Claimed Passing
- Live PostgreSQL + PostGIS migration execution (`001` & `002`) has **not** succeeded yet due to the malformed local `DATABASE_URL`.
- Live Cloudflare Turnstile challenge completion in a real browser has **not** been executed (no live Turnstile keys configured).
