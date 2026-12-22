# Test Results — SafeRoute AI v2.0

**Execution Date:** 2026-12-22  
**Branch / Commit:** `feature/v2-evidence-aware-routing` (`6d3d87e`)  
**Environment:** Windows, Python `3.15.3` (`backend/.venv`), Node `26.15.1`, Vite `6.4.6`

---

## 1. Backend Automated Test Suite (`pytest -v --tb=short`)
- **Command:** `Set-Location d:\SafeRouteAI\backend; .\.venv\Scripts\python.exe -m pytest -v --tb=short`
- **Result:** **`76 passed, 2 warnings in 21.39s`** (exit code `0`)
- **Coverage by Suite:**
  | Test File | Count | Focus |
  |---|---:|---|
  | `test_api.py` | 4 | Health, v1 compare, bounds validation, facilities & reports |
  | `test_arrival_risk_v2.py` | 5 | Arrival-time weather heuristics, no flood/ML inference, lead-time uncertainty, outages, departure comparison API |
  | `test_auth_rbac.py` | 3 | Guest access, JWT rejection, RBAC & personal data isolation |
  | `test_carre.py` | 8 | CARRE weights, priors, expiry, monotonicity, bounds, suppression |
  | `test_emergency_access_v2.py` | 5 | Verified vs unverified facilities, motorway exclusion for walk, empty honesty, cache hit, v1 SOS preserved |
  | `test_evidence_engine.py` | 9 | Missing vs low-risk, decay/expiry, conflicts, invalid inputs, weight validation, synthetic flag, v2 API, v1 backward compat |
  | `test_hardening.py` | 2 | Hazard TTL windows, Turnstile enforcement |
  | `test_hazard_trust_v2.py` | 6 | Geospatial duplicates, self/repeat confirm block, disputed transition, expiry & terminal states, provisional warning, RBAC/tampering |
  | `test_jwks_auth.py` | 3 | ES256/RS256 JWKS verification, outage fail-closed `503`, HTTPS enforcement |
  | `test_mobility_profiles.py` | 5 | Unvalidated defaults, overrides validation, cross-mode divergence (`Car`/`Motorcycle`/`Pedestrian`), access rules, API |
  | `test_phase1.py` | 4 | Mode weights, weather mapping, offline geocode, multi-mode compare |
  | `test_phase2.py` | 2 | Admin fail-closed, moderation & snapshot publish |
  | `test_phase3.py` | 2 | Incident ingestion & dedicated walk graph |
  | `test_phase4.py` | 3 | Spatial index equivalence, ML promotion guard, security headers |
  | `test_risk_routing_v2.py` | 6 | A\* == Dijkstra on 4 distinct corridors, missing != 0 risk, access/one-way, detour cap, disconnected, API |
  | `test_routing.py` | 4 | One-way, parallel edges, closures, disconnected |
  | `test_v2_phase1.py` | 5 | dotenv precedence, no silent DB fallback, 12 OSM tags, break-glass off, Turnstile replay |
  | **Total** | **76** | **76 / 76 passed (0 failed, 0 skipped)** |

- **Warnings (non-blocking):**
  1. `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead.`
  2. `StarletteDeprecationWarning: 'HTTP_422_UNPROCESSABLE_ENTITY' is deprecated. Use 'HTTP_422_UNPROCESSABLE_CONTENT' instead.`

## 2. Live External API Verification (Run Separately From Pytest)
- **Open-Meteo Hourly Forecast API (`19.88, 75.33`):**
  - `status: live` | `slots: 48` | `resolution: hourly` | `is_fixture: False`
  - `fetched_at: 2026-12-22T17:50:25.861691+00:00`
  - Current slot: `Clear sky` | `hazard: 0.08` | `quality: 0.78` | `precip_mm: 0.0` | `vis_m: 15200.0` | `wind_kmh: 9.1` | `flood_inferred: False`

## 3. Frontend Production Build & Dependency Audit
- **`npm run build`:** **`✓ 1673 modules transformed`**, **`✓ built in 3.44s`** (exit code `0`).
  - `dist/index.html`: `0.79 kB` (`gzip: 0.45 kB`)
  - `dist/assets/index-IicUmDsu.css`: `32.83 kB` (`gzip: 9.98 kB`)
  - `dist/assets/index-C4RffZ48.js`: `711.67 kB` (`gzip: 205.09 kB`) — existing Vite chunk-size warning (`>500 kB`).
- **`npm audit --json`:** **`0 vulnerabilities`** (`prod: 20`, `dev: 111`, `total: 130`).
- **`pip check`:** **`No broken requirements found.`**

## 4. Known Test Gaps (Not Executed in This Audit)
- Live end-to-end PostgreSQL/PostGIS migration `003` / `004` + Supabase RLS policy tests (blocked by local `.env` `DATABASE_URL` unescaped `@` characters; migrations `003` and `004` await user approval).
- Automated Playwright/Cypress browser E2E tests and formal WCAG screen-reader audit at `360 px`.
- Live Cloudflare Turnstile verification (live credentials not configured locally).
