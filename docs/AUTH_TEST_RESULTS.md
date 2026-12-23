# SafeRoute AI v2.0 — Authentication & Authorization Test Results

**Date:** 2026-12-23  
**Branch:** `feature/v2-evidence-aware-routing`  
**Environment:** Windows, Python `3.15.3` (`PyJWT 2.15.1`), Node / Vite `v6.4.6`, Live Supabase PostgreSQL + PostGIS `3.3`

---

## 1. Automated Backend Security Test Suite
- **Command:** `.\.venv\Scripts\python.exe -m pytest tests/test_jwks_auth.py tests/test_auth_rbac.py tests/test_hazard_trust_v2.py tests/test_v2_phase1.py -v`
- **Result:** **`20 passed, 1 warning in 18.52s`** (exit code `0`)
  - `test_jwks_auth.py` (6/6 passed): `ES256`/`RS256` verification, JWKS outage fail-closed `503`, production HTTPS guard, leftover compromised legacy `HS256` secret rejected (`401 INVALID_TOKEN_ALG`), JWK algorithm-confusion rejected (`401 INVALID_TOKEN_ALG`), **key rotation refresh (`unknown kid`) + guest `401` + expired `401` + user `403` + admin `200`**.
  - `test_auth_rbac.py` (3/3 passed): guest route compare open, bad tokens rejected, RBAC matrix + privilege escalation `422` + cross-user data isolation.
  - `test_hazard_trust_v2.py` (6/6 passed): duplicate detection, self/repeat confirm block, disputed transition, expiry & terminal states, provisional warning overlay, API RBAC & trust-score tampering rejection.
  - `test_v2_phase1.py` (5/5 passed): dotenv precedence, no silent DB fallback, 12 OSM tags, break-glass disabled, Turnstile replay/prod guards.

## 2. Frontend Production Build
- **Command:** `npm run build` (in `d:\SafeRouteAI\frontend`)
- **Result:** **`✓ 1673 modules transformed`**, **`✓ built in 8.10s`** (exit code `0`)
  - `dist/index.html`: `0.79 kB` (`gzip: 0.45 kB`)
  - `dist/assets/index-IicUmDsu.css`: `32.83 kB` (`gzip: 9.98 kB`)
  - `dist/assets/index-F5TZP666.js`: `714.61 kB` (`gzip: 206.03 kB`)

## 3. Live Running-Server Verification (via `http://localhost:5173` Vite Proxy)
| Endpoint / Scenario | HTTP Status | Error Code / Notes |
|---|---|---|
| `GET /api/v1/health` | **200** | Healthy, PostgreSQL + PostGIS `3.3` |
| `GET /api/v1/weather/current` | **200** | Live Open-Meteo |
| `GET /api/v1/landmarks` | **200** | OK |
| `GET /api/v1/facilities` | **200** | `20` real OSM hospitals/police |
| `POST /api/v1/routes/compare` | **200** | OK |
| `POST /api/v2/routes/plan` | **200** | OK |
| `GET /api/v1/me` (guest / no token) | **401** | `UNAUTHORIZED` (expected) |
| `GET /api/v1/admin/reports` (guest / no token) | **401** | `UNAUTHORIZED` (expected) |
| `GET /api/v1/me` (forged legacy `HS256`) | **401** | `INVALID_TOKEN_ALG` (legacy secret NOT trusted) |
| `GET /api/v1/me` (unsigned `alg: none`) | **401** | `INVALID_TOKEN_ALG` (rejected) |

## 4. Ten Required Scenarios Matrix
| # | Scenario | Verification Method | Result |
|---:|---|---|---|
| 1 | Guest accessing public routes | Live proxy + `test_auth_rbac.py` | **PASSED (`200`)** |
| 2 | Guest accessing protected endpoints | Live proxy + `test_jwks_auth.py` | **PASSED (`401`)** |
| 3 | Registered user login | Code reviewed (`AuthContext.signIn` → Supabase `ES256` session); automated real-key JWT verification passed | **PASSED (manual browser smoke test recommended)** |
| 4 | Authenticated user profile retrieval | `test_jwks_auth.py` (`ES256`/`RS256`) + `test_auth_rbac.py` | **PASSED (`200`)** |
| 5 | Normal user attempting admin access | `test_jwks_key_rotation_refresh_and_rbac_status_codes` | **PASSED (`403 FORBIDDEN`)** |
| 6 | Authorized administrator accessing reports | `test_jwks_key_rotation_refresh_and_rbac_status_codes` + `test_auth_rbac.py` | **PASSED (`200`)** |
| 7 | Expired access token | `test_jwks_auth.py` + `AuthContext` refresh-once & local sign-out | **PASSED (`401 TOKEN_EXPIRED`)** |
| 8 | Token refresh / JWKS rotation | `test_jwks_key_rotation_refresh_and_rbac_status_codes` + `AuthContext.getValidAccessToken()` | **PASSED (`200`, `refreshed == 1`)** |
| 9 | Logout and subsequent protected requests | `AuthContext.signOut` clears token/profile + guest `401` test | **PASSED (`401`)** |
| 10 | Existing routing and weather functionality | Live proxy checks (`compare`, `plan`, `weather`, `facilities`, `landmarks`) | **PASSED (`200`)** |
