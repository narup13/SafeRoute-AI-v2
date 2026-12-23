# Deployment Test Results — SafeRoute AI v2.0

**Date:** 2026-12-23  
**Branch:** `feature/v2-evidence-aware-routing`  
**Environment:** Windows, Python `3.15.3`, Node `26.15.1`, Vite `6.4.6`

---

## 1. Backend Test Suite (`pytest -v --tb=short`)
- **Command:** `.\.venv\Scripts\python.exe -m pytest -v --tb=short` (in `d:\SafeRouteAI\backend`)
- **Result:** **`82 passed, 1 warning in 23.93s`** (exit code `0`)
  - Includes 3 new tests in `backend/tests/test_predeployment.py`:
    - `test_compressed_real_osm_pilot_bundle_loads_with_tags_and_facilities` — **PASSED** (`1.51 MB` total, 9,634 drive nodes / 25,185 edges, 7,028 walk nodes / 19,470 edges, 20 real facilities, all 12 OSM tags preserved)
    - `test_create_hazard_store_refuses_ephemeral_sqlite_in_production` — **PASSED** (fails fast when `DATABASE_URL` missing or migration `004` not applied)
    - `test_production_cors_has_no_localhost_fallback` — **PASSED**

## 2. Pytest Warning Investigation (2 → 1)
1. **FIXED — `HTTP_422_UNPROCESSABLE_ENTITY` deprecation warning:** Replaced 7 occurrences across `backend/app/routers/evidence_v2.py` and `backend/app/routers/routes_v2.py` with `status.HTTP_422_UNPROCESSABLE_CONTENT`. Warning is now **gone**.
2. **Remaining (upstream Starlette advisory, harmless):** `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead.` (comes from `fastapi/testclient.py`, not project code).

## 3. Frontend Production Build (`npm run build`)
- **Result:** **`✓ 1673 modules transformed`**, **`✓ built in 2.94s`** (exit code `0`)
  - `dist/index.html`: `0.79 kB` (`gzip: 0.45 kB`)
  - `dist/assets/index-IicUmDsu.css`: `32.83 kB` (`gzip: 9.98 kB`)
  - `dist/assets/index-F5TZP666.js`: `714.61 kB` (`gzip: 206.03 kB`)

## 4. Full Process Memory (OS Working Set / RSS)
- Base Python process: **`35.1 MB`**
- Real drive graph (`osm_csn_drive.json`, `PreparedGraph`, 20 facilities): **`138.0 MB` cur / `139.1 MB` peak**
- Real drive + walk graphs loaded together: **`210.3 MB` cur / `210.3 MB` peak** (~`301 MB` headroom under Render Free `512 MB`)

## 5. Secret Scan & Local Hygiene
- **`git grep` (tracked files):** zero real JWTs (`eyJhbGciOi`), zero `sb_secret_` keys, zero `postgresql://postgres.` URIs.
- **`frontend/dist/assets/*.js`:** single match on literal string `"sb_secret_"` inside the client-side safety guard `RAW_PUBLIC_KEY.startsWith("sb_secret_")` — **zero** actual secret values in bundle.
- **`.env.txt` (`325` B, gitignored):** contains key names `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_JWT_SECRET`, `SUPABASE_JWT_AUDIENCE` (Notepad backup — **delete outside/inside repo**; contents NOT printed).
- **`saferoute run commands.txt` (`201` B, untracked):** scanned with regex — **no** credentials, URIs, JWTs, or API keys found.
- **`.env.example` & `frontend/.env.example`:** placeholders only.
