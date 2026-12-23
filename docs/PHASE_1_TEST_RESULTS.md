# SafeRoute AI v2.0 — Phase 1 Test Results

**Branch:** `feature/v2-evidence-aware-routing`  
**Updated:** 23 December 2026 (Post-DB-Recovery Live Verification)  
**Environment:** Windows, Python `3.15.3` (`backend/.venv`), Node / Vite `v6.4.6`.

---

## 1. Automated Backend Suite (`pytest -v --tb=short`)
- **Command:** `.\.venv\Scripts\python.exe -m pytest -v --tb=short` (in `d:\SafeRouteAI\backend`)
- **Result:** **`78 passed, 2 warnings in 46.09s`** (exit code `0`)
  - Includes all Phase 1 tests (`test_v2_phase1.py`), `WeakKeyDictionary` routing cache fix (`test_routing.py`), JWKS/legacy-secret-kill/algorithm-confusion tests (`test_jwks_auth.py`), RBAC/isolation (`test_auth_rbac.py`), plus v2.0 suites (`test_evidence_engine.py`, `test_risk_routing_v2.py`, `test_mobility_profiles.py`, `test_hazard_trust_v2.py`, `test_arrival_risk_v2.py`, `test_emergency_access_v2.py`).
  - Non-blocking warnings: Starlette `httpx2` and `HTTP_422_UNPROCESSABLE_CONTENT` deprecation notices.

## 2. Frontend Production Build (`npm run build`)
- **Command:** `npm run build` (in `d:\SafeRouteAI\frontend`)
- **Result:** **Succeeded in `8.98s`** (exit code `0`)
  - `dist/index.html`: `0.79 kB` (gzip `0.45 kB`)
  - `dist/assets/index-IicUmDsu.css`: `32.83 kB` (gzip `9.98 kB`)
  - `dist/assets/index-BltwStid.js`: `711.93 kB` (gzip `205.24 kB`)

## 3. Environment & Git Exclusion Verification (No Secrets Printed)
- Root `.env`: `DB_CONFIG: True`, `HOST: aws-1-eu-west-1.pooler.supabase.com`, `PORT: 5432`, `ALLOW_LEGACY_HS256: False`, `LEGACY_JWT_SECRET_SET: True` *(ignored by default kill-switch — remove after revocation)*, `PUB_KEY_SET: False`, `SEC_KEY_SET: False`.
- `frontend/.env`: `VITE_SUPABASE_URL=SET`, `VITE_SUPABASE_ANON_KEY=SET` *(migrate to `VITE_SUPABASE_PUBLISHABLE_KEY`)*.
- `git ls-files` check: **only** `.env.example` and `frontend/.env.example` are tracked — zero `.env`, `.sqlite`, `.bak`, or `service_role` files committed.
- **Warning:** Untracked `?? .env.txt` detected in repo root (delete or move outside the repository).

## 4. Live External & Running-Server Verification (2026-12-23)
| Check | Result | Notes |
| --- | --- | --- |
| **Supabase PostgreSQL `SELECT 1, PostGIS_Version()`** | **PASSED** | `(1, '3.3 USE_GEOS=1 USE_PROJ=1 USE_STATS=1')` |
| **Tables & RLS check** | **PASSED** | `user_profiles` (RLS `True`, `1` row), `emergency_contacts` (RLS `True`), `saved_locations` (RLS `True`), `hazard_reports` (RLS `True`), `moderation_events` (RLS `True`), `snapshots`, `sources`. Migrations `003`/`004` NOT executed yet. |
| **Supabase JWKS endpoint** | **PASSED (`HTTP 200`)** | `KEYS: 1`, `ALGS: ['ES256']`, `KIDS_OK: True` |
| **Live backend (`127.0.0.1:8000/api/v1/health`)** | **PASSED (`200`)** | `ok`, `observed`, `9634` nodes, `25185` edges |
| **Vite proxy (`localhost:5173/api/v1/health`)** | **PASSED (`200`)** | `ok` (`FRONTEND_HTML: 200 True`) |
| **Facilities API (`localhost:5173/api/v1/facilities`)** | **PASSED (`200`)** | `20` real OSM locations (`is_synthetic: False`); infinite retry loop fix confirmed in `App.jsx` (`e73d122`). |
| **Compare v1 (`POST /api/v1/routes/compare`)** | **PASSED (`200`)** | `routes=1`, `has_ev_summary=True` |
| **Plan v2 (`POST /api/v2/routes/plan`)** | **PASSED (`200`)** | `fastest: 13.79 min / 6.291 km`, `shortest_distance: 15.01 min / 6.198 km` |
| **Auth `/api/v1/me` (unauth / forged HS256)** | **PASSED (`401`)** | Forged `HS256` rejected with `401 INVALID_TOKEN_ALG` |
| **RBAC `/api/v1/admin/reports` (unauth)** | **PASSED (`401`)** | Fails closed |
| **Live Turnstile Siteverify** | **NOT RUN (keys unset)** | Covered via mocked unit tests only. |

## 5. Never Claimed Passing
- Live Cloudflare Turnstile challenge completion in a real browser has **not** been executed (keys unset).
- Migrations `003_road_segment_evidence.sql` and `004_hazard_trust_and_verification.sql` have **not** been executed against Supabase yet (preview only).
- Full interactive authenticated browser login/logout with the newly rotated `sb_publishable_...` key has **not** yet been run (still pending key migration in `.env` and `frontend/.env`).
