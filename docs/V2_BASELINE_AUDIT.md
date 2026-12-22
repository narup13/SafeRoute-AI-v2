# SafeRoute AI v2.0 — Phase 0 Baseline Audit (`V2_BASELINE_AUDIT.md`)

**Team:** NaviSentinels  
**Workspace:** `D:\SafeRouteAI`  
**Active Branch Inspected:** `feature/v2-evidence-aware-routing` (HEAD `41a364c`; branches: `main` @ `a03f156`, `feat/supabase-auth-p0-fixes`, `feature/v2-evidence-aware-routing`)  
**Working Tree:** Clean  
**Audit Date:** 22 December 2026  
**Constraint Observed:** Read-only planning phase. No source code modified, no packages installed, no database migrations executed, no deployments triggered, and no `.env` values read or exposed.

> **Missing Input Flagged Honestly:** `docs/research` **does not exist** in `D:\SafeRouteAI\docs\` (nor were any `*research*`, `*competitor*`, `.pdf`, `.docx`, or `.pptx` files found anywhere in the workspace outside `node_modules`/`.venv`). Only `DEPLOYMENT.md`, `LAUNCH_GATE_CHECKLIST.md`, and `PRIVACY_POLICY.md` exist in `docs/`. No competitor claims are invented in this document.

---

## 1. Actual Architecture (Frontend, Backend, Database, Auth)

### Frontend (`frontend/`)
- **Stack:** React 18.3, Vite 6.4, Leaflet 1.9 (`tile.openstreetmap.org` default, configurable via `VITE_TILE_URL`), `lucide-react`, `i18next` + `react-i18next` (EN/MR/HI JSON locales with 62/62/62 parity), `@supabase/supabase-js`, PWA manifest + Service Worker (`public/sw.js`), IndexedDB offline route cache (`src/utils/offlineCache.js`).
- **Entry & Shell:** `main.jsx` wraps `<App />` in `<ErrorBoundary>` and `<AuthProvider>`.
- **Components (11):** `TripForm`, `PlaceSearchInput`, `RouteMap`, `RouteCard`, `EvidencePanel`, `ReportForm` (Quick Hazard + Campus Field Audit), `FacilityPanel`, `SourceModal`, `ModeratorModal`, `PrivacyModal`, `AuthModal`, `StatusBanner`, plus `ErrorBoundary`.
- **State / Config:** `frontend/.env` (`131 B`, gitignored — contents not inspected) and `frontend/.env.example`.

### Backend (`backend/`)
- **Stack:** FastAPI, Uvicorn, Pydantic v2, NetworkX `MultiDiGraph`, `httpx`, `PyJWT[crypto]` (`2.15.1`), `psycopg[binary]` (`3.3.10`). Local interpreter is Python `3.15.3` while `Dockerfile` and `.github/workflows/ci.yml` pin Python `3.12`.
- **Routers (`backend/app/routers/`):**
  - `health.py`: `GET /api/v1/health`
  - `routes.py`: `POST /api/v1/routes/compare`, `GET /api/v1/landmarks`
  - `data.py`: `GET /api/v1/data/status`
  - `live.py`: `GET /api/v1/weather/current`, `GET /api/v1/geocode`
  - `facilities.py`: `GET /api/v1/facilities`
  - `reports.py`: `POST /api/v1/reports`, `GET /api/v1/reports` (public notes redacted)
  - `me.py`: `GET /api/v1/me`, `PATCH /api/v1/me`, `GET /api/v1/me/reports`, `GET/POST/DELETE /api/v1/me/contacts`, `GET/POST/DELETE /api/v1/me/locations`
  - `admin.py`: `GET /api/v1/admin/reports`, `POST /api/v1/admin/reports/{id}/review`, `POST /api/v1/admin/snapshots/publish`
- **Services (`backend/app/services/`):** `compare_service.py`, `weather_service.py` (Open-Meteo, 90-min TTL), `geocode_service.py` (local landmarks → Photon → Nominatim, 1-hr TTL), `rate_limit.py` (Upstash Redis REST + in-memory fallback), `snapshot_publisher.py`.
- **Config:** `.env` (`321 B`, gitignored — contents not inspected) and `.env.example`.

### Database (`backend/app/data/db.py`, `backend/migrations/`)
- **Dual adapter:** `SQLiteDatabase` (active locally at `data/runtime/saferoute.sqlite`, `77,824 B`; backup `saferoute.sqlite.bak`, `40,960 B`) and `PostgresPostGISDatabase` (activated when `DATABASE_URL` is non-empty).
- **Migrations:**
  - `001_postgis_hazard_reports.sql`: PostGIS extension, `snapshots`, `sources`, `hazard_reports` (`GEOGRAPHY(POINT, 4326)` + GIST index), `moderation_events`.
  - `002_users_and_roles.sql` (+ `002_users_and_roles_rollback.sql`): `user_profiles`, `emergency_contacts`, `saved_locations`, nullable `hazard_reports.submitted_by`, `moderation_events.reviewer_id`, `has_role()`, `handle_new_auth_user()`, `prevent_role_self_escalation()`, and RLS on all 7 tables.
- **Runtime Verification Status:** SQLite path is tested via `pytest`; **PostgreSQL + PostGIS migrations (`001` & `002`) have NOT been executed against a live Supabase instance** in this workspace.

### Authentication (`backend/app/auth.py`, `frontend/src/context/AuthContext.jsx`)
- **JWKS-first asymmetric verification** (`ES256` / `RS256` via cached `PyJWKClient`, `timeout=5 s`), rejecting `alg: none`, missing `kid`, unknown `kid`, wrong `iss`/`aud`, expired `exp`, and downgraded `HS256` when `SUPABASE_JWT_SECRET` is blank.
- **DB-authoritative RBAC:** `guest` (unauthenticated), `user`, `moderator`, `admin`. Client metadata `role` is ignored; `PATCH /api/v1/me` uses `extra="forbid"`.
- **Optional break-glass key:** `MODERATOR_API_KEY` (constant-time `secrets.compare_digest`).

---

## 2. Routing Algorithm & Risk-Optimization Assessment

### Does Route Selection Genuinely Optimize Risk or Merely Score Conventional Routes?
- **Answer: SafeRoute AI genuinely optimizes edge-level risk & uncertainty during path search** — it does **not** merely score 2–3 conventional fastest routes.
- **Mechanism verified in `backend/app/routing/engine.py`:**
  1. `PreparedGraph` pre-groups directed forward/reverse adjacency and parallel edge keys once per snapshot; `SpatialNodeIndex` performs uniform-grid nearest-node snapping.
  2. `_bidirectional_astar()` runs optimal bidirectional A\* on nonnegative CARRE edge cost:  
     $$\text{cost}_e = t_e \cdot [1 + \lambda r_e + \mu (1 - c_e)]$$
  3. Runs fastest baseline ($\lambda = 0$), **6 risk-aware passes** ($\lambda \in \{0.5, 1.0, 2.0, 4.0, 8.0, 15.0\}$), and a pure-risk pass ($\lambda = 25.0, \mu = 0.0$).
  4. Deduplicates paths by directed edge-key tuples, enforces hard detour cap $T \le T_{\text{fast}} \cdot (1 + \text{detour\_cap})$, and returns fastest + single lowest-exposure eligible alternative (suppressing recommendation if confidence `< 60`, confidence gap `> 15`, or per-factor coverage gap `> 0.25`).
- **Two Crucial Limitations for v2.0:**
  1. **Approximate Lagrangian scalarization:** Searching discrete $\lambda$ values can miss optimal feasible routes lying in non-convex regions of the Pareto frontier compared to an exact Constrained Shortest Path (CSP / resource-constrained A\*) solver.
  2. **Data reality on real OSM graphs:** On `osm_csn_drive.json` (`25,185` edges) and `osm_csn_walk.json` (`19,470` edges), **0%** of edges have `lit`, `surface`/`smoothness`, or `accident_history` evidence. With uniform city-scale weather overlaid, every edge has identical risk, so optimization currently returns the fastest path and **correctly suppresses** recommendations (`Confidence: 16/100` with live weather, `0/100` stored).

### Current Safety Scoring (`backend/app/risk/carre.py`)
- **Rule-based deterministic baseline** (NOT machine learning):
  - `drive`: `accident_history=0.35`, `road_surface=0.25`, `lighting=0.20`, `weather=0.20`.
  - `two_wheeler` (beta): `0.25 / 0.32 / 0.20 / 0.23`, time mult `0.94`.
  - `walk` (beta when no dedicated walk graph): `0.28 / 0.22 / 0.32 / 0.18`, time mult `6.2`.
  - Missing/expired prior: $p_i = 0.5$, $q_i = 0$.
  - Daytime lighting dampener: `0.45×` when IST hour is `06:00–17:59`.
- **ML status:** `scripts/train_calibrated_model.py` is an offline L2 logistic-regression pipeline with spatial/temporal holdout and quadrant bias audit. **No trained ML model is active or validated.**

---

## 3. Hardcoded Values, Mock Datasets, Simulated & Incomplete Features

| Category | Location | Details |
| --- | --- | --- |
| **Synthetic dataset** | `data/fixtures/demo_graph_snapshot.json` | 20 nodes, 73 edges, 6 facilities — 100% synthetic proxies (`is_synthetic: True`). |
| **Unpopulated real evidence** | `data/runtime/osm_csn_{drive,walk}.json` | Real road geometry (`25,185` drive / `19,470` walk edges), but **`0` `lit`, `0` `surface`, `0` incident records**. |
| **Missing facilities artifact** | `data/runtime/osm_facilities.json` | Not present on disk (Overpass public mirrors returned `502`/timeouts). |
| **Hardcoded hazard severities** | `backend/app/services/snapshot_publisher.py` | `HAZARD_TO_FACTOR` maps types to fixed constants (`pothole=0.78`, `poor_lighting=0.84`, `flooding=0.88`, `obstruction=0.94`). |
| **Hardcoded weights / priors** | `backend/app/risk/carre.py` | Provisional `FACTOR_WEIGHTS`, `MODE_FACTOR_WEIGHTS`, `MODE_TIME_MULTIPLIERS`, prior `0.5`, daytime factor `0.45`. |
| **Hardcoded fallback landmarks** | `frontend/src/App.jsx` | 7 Chhatrapati Sambhajinagar locations used when real OSM snapshot returns `landmarks: []`. |
| **Hardcoded audit corridors** | `frontend/src/components/ReportForm.jsx` | 4 corridor anchor coordinates (Dr. BAMU, Jalna Rd, CIDCO, Railway Station). |
| **Simulated UI toggle** | `TripForm.jsx` / `compare_service.py` | `scenario: "limited_evidence"` strips lighting & incident data to preview Screen 04. |
| **Incomplete features** | Multiple | No frontend Turnstile widget; no `reviewer_note`/audit photo upload; no report edit flow; no cloud snapshot storage sync; no live Postgres/Redis verification; secondary modal strings remain English-only under `MR`/`HI`. |

---

## 4. Existing API Contracts & Reusable Modules

### API Endpoints (v1.0 — all must remain backward-compatible in v2.0)
- Public: `GET /health`, `POST /routes/compare`, `GET /data/status`, `GET /landmarks`, `GET /weather/current`, `GET /geocode`, `GET /facilities`, `POST /reports`, `GET /reports` (notes redacted).
- Authenticated (`Bearer <supabase_jwt>`): `GET /me`, `PATCH /me`, `GET /me/reports`, `GET/POST/DELETE /me/contacts`, `GET/POST/DELETE /me/locations`.
- RBAC (`moderator` | `admin`): `GET /admin/reports`, `POST /admin/reports/{id}/review`, `POST /admin/snapshots/publish`.

### Highly Reusable v1.0 Modules for v2.0
- `backend/app/auth.py` (JWKS-first `ES256`/`RS256` verification + DB RBAC).
- `backend/app/routing/engine.py` (`SpatialNodeIndex`, `PreparedGraph`, `_bidirectional_astar`).
- `backend/app/risk/carre.py` (deterministic transparent baseline fallback).
- `backend/app/services/weather_service.py` & `geocode_service.py` (TTL caching + graceful fallback).
- `backend/app/services/rate_limit.py` (Upstash Redis + memory fallback).
- `backend/app/data/db.py` + `migrations/001` & `002` (clean dual-DB adapter).
- `scripts/extract_from_pbf.py`, `scripts/ingest_incidents.py`, `scripts/train_calibrated_model.py`.
- `frontend/src/components/` (all 12 UI components, `react-i18next`, PWA shell, IndexedDB cache).

---

## 5. Security Vulnerabilities & Unresolved P0 Findings (Verified)

| Severity | Finding | Location |
| --- | --- | --- |
| **P0 (NEW CATCH)** | **`backend/app/config.py` does NOT call `load_dotenv()`.** Even though `.env` exists locally and `python-dotenv` is installed via `uvicorn[standard]`, launching via `start_dev.ps1` or plain `uvicorn` silently ignores `.env` unless `--env-file ../.env` or PowerShell `$env:*` is passed! | `backend/app/config.py`, `start_dev.ps1` |
| **P0 (NEW CATCH)** | **Supabase-specific `auth.users` trigger breaks plain PostgreSQL / Neon.** `PostgresPostGISDatabase._init_schema()` runs `002_users_and_roles.sql` automatically on startup, which references `auth.users` and `auth.uid()` — works on Supabase, fails on non-Supabase Postgres (e.g., Neon). | `backend/app/data/db.py`, `002_users_and_roles.sql` |
| **P1** | **`osm_tags` dropped during `load_snapshot()`:** `prepare_graph.py` writes `highway`, `oneway`, `maxspeed_kmh`, and `osm_tags`, but `loader.py` drops them — blocking v2.0 road-class priors, coverage heatmaps, and turn-risk modeling. | `backend/app/data/loader.py` |
| **P1** | **Break-glass `MODERATOR_API_KEY` has no per-person audit identity** (`user_id="break-glass-admin"`) and bypasses JWKS; should default disabled in production. | `backend/app/auth.py` |
| **P1** | **Frontend lacks Cloudflare Turnstile widget**, so enabling `TURNSTILE_SECRET_KEY` on backend would block legitimate hazard reports. | `frontend/src/components/ReportForm.jsx` |
| **P1** | **Live integration gaps:** Postgres+PostGIS, RLS triggers, Upstash Redis, Sentry (`sentry-sdk` absent from `requirements.txt`), and `osm_facilities.json` are unverified against live services. | Multiple |
| **P2** | **No automated frontend (Vitest) or E2E (Playwright) tests.** Only backend `pytest` exists (35 tests verified passing at commit `41a364c`). | `frontend/` |
| **P2** | **Python version drift:** Local venv is `3.15.3`; `Dockerfile` and `ci.yml` pin `3.12`. | `Dockerfile`, `ci.yml` |
| **P2** | **Missing `docs/research`:** Competitor research report referenced in prompt is not present in the workspace. | `docs/` |
| **P2** | **Public `tile.openstreetmap.org` usage** requires migrating to a dedicated tile host / Protomaps PMTiles before high traffic. | `frontend/.env.example` |
| **P2** | **Vite main chunk size advisory** (`682.63 kB` / `197.86 kB` gzipped) — benefit from `manualChunks` code-splitting. | `frontend/vite.config.js` |

*(No exposed secrets or API keys were found in committed source code. `npm audit` reported `0` vulnerabilities and `pip check` reported no broken packages in prior checks.)*
