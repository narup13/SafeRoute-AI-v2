# SafeRoute AI — Comprehensive Technical Audit (`PROJECT_AUDIT.md`)

**Audit Date:** 22 December 2026  
**Project Path:** `d:\SafeRouteAI`  
**Audit Scope:** Full read-only review of architecture, code quality, data integrity, ML vs. rule-based status, cybersecurity/privacy, frontend-backend integration, UX/accessibility, performance, test coverage, and GitHub/deployment readiness.  
**Constraint Observed:** **Zero existing source files were modified or deleted.**

---

## 1. Executive Summary

SafeRoute AI is a well-structured **modular monolith** decision-support application implementing the core CARRE (*Confidence-Aware Risk Routing Engine*) baseline, a React + Leaflet mobile-first UI (6 wireframe flows + EN/MR/HI i18n + PWA/IndexedDB offline fallback), dual SQLite/PostGIS persistence, an authenticated fail-closed moderator queue, and real OpenStreetMap drive/walk graphs for Chhatrapati Sambhajinagar.

**Critical honest finding:**
- **Software engineering quality:** Strong MVP/hackathon-ready foundation (**0 npm vulnerabilities**, **0 broken pip packages**, **0 hardcoded secrets**, **29/29 pytest tests passing** in prior run, clean Vite production build).
- **Data & ML reality:** **No trained machine learning model is currently active.** All risk scoring is deterministic, rule-based CARRE math. The **real** OSM graphs (`osm_csn_drive.json` and `osm_csn_walk.json`) currently contain **`0%` lighting (`lit`), `0%` road surface (`surface`/`smoothness`), and `0%` real crash/incident records**. As a result, real OSM routing honestly suppresses lower-risk recommendations (`Confidence: 0/100` stored; `16/100` with live Open-Meteo city weather).
- **Deployment blockers:** Git is **not initialized**, `.dockerignore` is **missing**, OSMnx `cache/` (`5.36 MB`) is **not in `.gitignore`**, `pytest` currently **pollutes the dev SQLite database**, `data/runtime/` snapshots are gitignored (so Render would deploy only the synthetic demo unless hosted externally), and PostgreSQL+PostGIS / Upstash Redis / Turnstile / Sentry paths have **not been verified against live services**.

---

## 2. Actual Technology Stack & Architecture

### Directory Overview (Verified on Disk)
- **Backend:** `backend/app/` (`main.py`, `config.py`, `risk/carre.py`, `routing/engine.py`, `data/{db,loader}.py`, `schemas/contracts.py`, `services/{compare,geocode,weather,snapshot_publisher,rate_limit}.py`, `routers/{health,routes,data,facilities,reports,live,admin}.py`), `backend/migrations/001_postgis_hazard_reports.sql`, `backend/tests/` (9 files).
- **Frontend:** `frontend/src/` (`App.jsx`, `main.jsx`, `index.css`, `api/client.js`, `components/` [11 components], `i18n/{index.js,translations.js}`, `locales/{en,mr,hi}.json`, `utils/offlineCache.js`), `frontend/public/` (`manifest.webmanifest`, `sw.js`, `icon.svg`, `_redirects`).
- **Offline Scripts:** `scripts/` (`build_demo_snapshot.py`, `prepare_graph.py`, `extract_from_pbf.py`, `fetch_facilities_osm.py`, `ingest_incidents.py`, `train_calibrated_model.py`, `requirements-graph.txt`).
- **Data Artifacts (Verified on Disk):**
  - `data/fixtures/demo_graph_snapshot.json` (`160 KB`): 20 nodes, 73 edges (`lit: 73`, `surf: 73`, `is_synthetic: True`)
  - `data/runtime/osm_csn_drive.json` (`11.28 MB`): **9,634 nodes, 25,185 edges** (`lit: 0`, `surf: 0`, `is_synthetic: False`)
  - `data/runtime/osm_csn_walk.json` (`8.71 MB`): **7,028 nodes, 19,470 edges** (`lit: 0`, `surf: 0`, `is_synthetic: False`)
  - `data/runtime/saferoute.sqlite` (`40 KB`): 5 tables (`snapshots`, `sources`, `hazard_reports`, `moderation_events`, `sqlite_sequence`) — **polluted by pytest runs** (5 approved, 10 pending_review, 5 rejected, 10 moderation events).
  - `data/runtime/osm_facilities.json`: **Not present** (real Overpass fetches previously returned 502/timeouts).
  - `data/templates/incidents_template.csv` (`526 B`): header/comment template only.
  - `cache/` (`5.36 MB`, 2 JSON files): unignored OSMnx HTTP cache files.

### Verified Tech Stack
| Layer | Actual Technology |
| --- | --- |
| **Frontend** | React 18.3, Vite 6.4, Leaflet 1.9, `lucide-react`, `i18next` + `react-i18next`, PWA Service Worker + IndexedDB |
| **Backend API** | FastAPI, Uvicorn, Pydantic v2, `httpx`, Python 3.15.3 locally (CI/Docker target Python 3.12) |
| **Routing Engine** | NetworkX `MultiDiGraph` loaded into custom `PreparedGraph` + `SpatialNodeIndex` (uniform grid buckets) + optimal **Bidirectional A\*** |
| **Database** | Dual adapter: `SQLiteDatabase` (active locally) and `PostgresPostGISDatabase` via `psycopg[binary]` (untested against live Postgres/PostGIS) |
| **External Live Feeds** | Open-Meteo (`api.open-meteo.com`, no key), Photon (`photon.komoot.io`), Nominatim fallback, OpenStreetMap tiles (`tile.openstreetmap.org`) |
| **Offline Data/ML Tooling** | OSMnx 2.2, GeoPandas 1.2, Shapely 2.2, PyProj 3.8, NumPy 2.5, Pandas 3.1 (optional `pyrosm` for PBF) |
| **CI/CD & Hosting Config** | GitHub Actions (`ci.yml`), `render.yaml`, `backend/Dockerfile`, `frontend/public/_redirects` |

---

## 3. Feature Implementation Status Matrix

### A. Implemented (Verified Working)
- **CARRE deterministic scoring engine** (`backend/app/risk/carre.py`): exact weights sum to 1.0, missing prior `p=0.5`, expiry exclusion, `< 60` confidence suppression, `±15` pt gap suppression, coverage-gap check, nighttime lighting sensitivity (IST +05:30).
- **Directed MultiDiGraph routing with Bidirectional A\* & SpatialNodeIndex** (`backend/app/routing/engine.py`): one-way streets, parallel edges, closure exclusion, multi-λ candidate search, detour cap `0–50%` (default `25%`), GeoJSON `[lon, lat]` output.
- **Full `/api/v1` REST API**: `/health`, `/routes/compare`, `/data/status`, `/landmarks`, `/weather/current`, `/geocode`, `/facilities`, `/reports` (GET/POST), `/admin/reports`, `/admin/reports/{id}/review`, `/admin/snapshots/publish`.
- **Live Open-Meteo weather integration** with 90-min TTL cache, quality downgrade on stale, and unavailable fallback (verified `200 OK`, `Overcast 20.7°C`, `quality: 0.78`).
- **Bounded geocoding proxy** (local landmarks → Photon → Nominatim fallback, 1 h cache, 30 req/min limiter).
- **Real OSM drive (`25,185` edges) and walk (`19,470` edges) graphs** generated and valid on disk.
- **All 6 UI wireframe screens** + `react-i18next` JSON locales (**62/62/62 exact key parity** across `en`, `mr`, `hi`).
- **Hazard-specific TTLs** (`flooding` 12 h, `obstruction` 24 h, `pothole`/`road_surface`/`poor_lighting` 30 d, `other` 14 d) & duplicate/corroboration detection.
- **Authenticated fail-closed moderator API** (`503` when key unset, `401` missing, `403` invalid, constant-time `secrets.compare_digest`) + versioned snapshot publisher + hot-reload with cache invalidation.
- **Navigation handoff** to Google Maps (up to 6 sampled waypoints) and OpenStreetMap Directions.
- **Security headers middleware**, `Escape`-key modal handling, DOM XSS escaping in Leaflet popups, plain-language Privacy Policy (`docs/PRIVACY_POLICY.md` + in-app modal).
- **PWA shell** (`manifest.webmanifest`, `sw.js`, `icon.svg`) + **IndexedDB dated offline route cache**.

### B. Partially Implemented / Unverified at Runtime
- **Dedicated `walk` graph loading:** `osm_csn_walk.json` exists on disk (`19,470` edges), but has **not** been end-to-end benchmarked via the running API for Chhatrapati Sambhajinagar OD pairs.
- **Emergency Facilities (`FR-07`):** API/UI/unverified warning work, but **`osm_facilities.json` is missing** (`0` facilities on real OSM snapshot due to Overpass 502/timeouts).
- **PostgreSQL + PostGIS (`db.py`, `001_postgis_hazard_reports.sql`):** Written and syntactically valid, **not tested against a live Postgres/PostGIS instance**.
- **Upstash Redis Rate Limiter (`rate_limit.py`):** Written, **not tested against live Upstash Redis** (runs memory fallback).
- **Cloudflare Turnstile anti-bot check (`reports.py`):** Server hook tested for missing token (`403`), **no frontend Turnstile widget** rendered yet, positive token verification unverified.
- **Sentry error tracking (`main.py`):** Optional hook present (`send_default_pii=False`), **`sentry-sdk` not in `backend/requirements.txt`**.
- **i18n completeness:** Primary screens translated (62 keys), but secondary labels/errors inside `ReportForm.jsx`, `ModeratorModal.jsx`, `SourceModal.jsx`, `PrivacyModal.jsx`, `TripForm.jsx` validation errors, and `FacilityPanel.jsx` empty state remain **hardcoded English**.
- **Responsive `360 px` & Screen Reader Audit:** CSS rules (`>= 44 px` targets, focus rings, ARIA roles) implemented; **manual screen-reader (NVDA/TalkBack) + `360 px` visual test not completed**.
- **PWA Service Worker:** Registers only in `import.meta.env.PROD`; offline reload behavior has **not** been tested via `vite preview` / deployed HTTPS.

### C. Missing / Not Yet Built
- **Lawful real-world incident dataset (`accident_history`)**: 0 real records loaded.
- **Real street-lighting & road-surface observations** along Chhatrapati Sambhajinagar corridors (0% on OSM).
- **Geofabrik `.osm.pbf` offline input file** (script `extract_from_pbf.py` exists, `pyrosm` not installed and no `.pbf` downloaded).
- **Git repository initialization** (`.git/` does not exist) and **`.dockerignore`**.
- **RBAC / per-moderator identity** (currently a single shared `MODERATOR_API_KEY` token; `moderation_events` doesn't record *who* reviewed).
- **Moderator UI `reviewer_note` input** & publish confirmation dialog.
- **Photo attachment & report edit/correction flow** (referenced in Core Doc 03 Screen 05).
- **Cloud snapshot storage sync** (e.g., Cloudflare R2 / Supabase Storage) so published snapshots persist across Render restarts.
- **Frontend automated tests** (Vitest/RTL), **E2E tests** (Playwright), and **API contract/coverage reporting** (`pytest-cov`).
- **8+ consenting user usability study** & legal dataset license sign-off (PRD §7 Launch Gate).

### D. Simulated / Synthetic / Hardcoded Data
- `scripts/build_demo_snapshot.py` → `data/fixtures/demo_graph_snapshot.json` (**100% synthetic** road scores, lighting, potholes, incidents, weather, and 6 demo reference facilities).
- `backend/app/services/snapshot_publisher.py` → `HAZARD_TO_FACTOR` uses **hardcoded heuristic severities** (`pothole=0.78`, `road_surface=0.82`, `poor_lighting=0.84`, `flooding=0.88`, `obstruction=0.94`, `other=0.68`).
- `backend/app/risk/carre.py` → `FACTOR_WEIGHTS` (`0.35 / 0.25 / 0.20 / 0.20`), `MODE_FACTOR_WEIGHTS`, `MODE_TIME_MULTIPLIERS` (`0.94` two-wheeler, `6.2` walk), and daytime lighting dampener (`0.45`) are **provisional heuristics**, not calibrated from empirical crash data.
- `frontend/src/App.jsx` → `FALLBACK_LANDMARKS` (7 hardcoded Chhatrapati Sambhajinagar locations; used automatically when real OSM snapshot returns `landmarks: []`).
- `frontend/src/components/ReportForm.jsx` → `AUDIT_CORRIDORS` (4 hardcoded corridor anchor points).

---

## 4. Genuine Machine Learning vs. Rule-Based Functionality

| Component | Classification | Honest Reality |
| --- | --- | --- |
| **CARRE scoring (`carre.py`)** | **Rule-based (deterministic)** | Weighted linear risk proxy with missing-data prior `0.5` and threshold suppression (`< 60`). **Not ML.** |
| **Bidirectional A\* + multi-λ search (`engine.py`)** | **Classical graph algorithm** | Exact optimal shortest-path search on nonnegative costs across 8 λ values. **Not ML.** |
| **Weather hazard mapping (`weather_service.py`)** | **Rule-based lookup** | Maps WMO codes/rain/visibility/wind to `[0, 1]` hazard. **Not ML.** |
| **Community hazard merging (`snapshot_publisher.py`)** | **Rule-based lookup** | Maps hazard category to fixed severity value. **Not ML.** |
| **ML Trainer (`scripts/train_calibrated_model.py`)** | **Genuine ML pipeline (NOT trained/active)** | L2-regularized Logistic Regression with spatial+temporal holdout, ethics proxy filter, and quadrant bias audit. Currently **unused** because no labeled real dataset exists (`>= 100` real rows required to promote). |

> **Hackathon / Stakeholder Clarity:** Never present CARRE scores as "AI-predicted accident probabilities" or claim model accuracy %. Describe SafeRoute AI accurately as a **confidence-aware, explainable routing engine with an ML calibration pipeline ready for real labeled data**.

---

## 5. Frontend–Backend Integration & API Verification

- **API client (`frontend/src/api/client.js`):** Cleanly handles Vite `/api` proxy locally and `VITE_API_BASE_URL` in production, parses `{ error: { code, message } }`, and surfaces network/HTTP errors.
- **Discrepancies / subtle bugs found:**
  1. **Score / confidence mismatch between endpoints:** `GET /api/v1/data/status` reports `overall_avg_confidence: 0.0/100` on the real OSM graph (stored snapshot only), whereas `POST /api/v1/routes/compare` overlays live Open-Meteo weather at request time and reports `16/100`. Clarify in UI/docs that `/data/status` excludes transient runtime weather.
  2. **`GET /api/v1/landmarks` returns `[]` on real OSM snapshot**, silently relying on frontend `FALLBACK_LANDMARKS`.
  3. **Duplicate `Proxy` creation on every render** in `App.jsx` (`const t = new Proxy(...)`); memoize or pass `tr` directly.
  4. **Unused local variable** `found_any_in_ring` in `backend/app/routing/engine.py` (line ~95).
  5. **Dead legacy file:** `frontend/src/i18n/translations.js` (`11.7 KB`) is completely unused after migrating to `react-i18next`.
  6. **Test pollution:** `test_api.py`, `test_phase2.py`, and `test_hardening.py` write directly to `data/runtime/saferoute.sqlite` instead of isolated `tmp_path` SQLite fixtures (20 bogus test rows & 10 moderation events already inside `saferoute.sqlite`).

---

## 6. Cybersecurity, Dependencies & Privacy Audit

### Passed Checks
- **Exposed secrets scan:** **0 API keys, passwords, or hardcoded secrets found** across `backend/`, `frontend/`, and `scripts/`.
- **`npm audit`:** **0 vulnerabilities** (`info: 0, low: 0, moderate: 0, high: 0, critical: 0`).
- **`pip check`:** **`No broken requirements found.`**
- **Auth design:** Fail-closed `MODERATOR_API_KEY` (`503` when unset), constant-time `secrets.compare_digest`, token kept in React memory only (never `localStorage`).
- **XSS protection:** Leaflet popups and div icons escape HTML via `escapeHtml()`.
- **HTTP security headers:** `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy: geolocation=(self)`, `HSTS` in production.
- **Privacy:** Zero raw OD coordinate logging by default, opt-in GPS only, Open-Meteo receives only city center coordinates, `sentry_sdk` sets `send_default_pii=False`, plain-language Privacy Policy included.

### Risks / Vulnerabilities to Address
1. **Medium — Single shared `MODERATOR_API_KEY` (no RBAC / actor tracking):** Cannot revoke one moderator independently or attribute audit events to a user.
2. **Medium — In-memory rate limiter default:** Resets on server restart and doesn't share state across replicas (until Upstash Redis env vars are configured).
3. **Medium — Missing Turnstile frontend widget:** Backend rejects missing tokens when `TURNSTILE_SECRET_KEY` is enabled, which would break the `Report` form unless the UI widget is added simultaneously.
4. **Low–Medium — Unpinned dependency versions:** `backend/requirements.txt` uses open `>=` ranges (no lockfile / hash pinning). Also `psycopg[binary]` is installed unconditionally even for SQLite-only deployments.
5. **Low–Medium — Missing `.dockerignore`:** `docker build` could send `node_modules`, `.venv`, `cache/`, and `data/runtime/saferoute.sqlite` into the Docker build context.
6. **Low — Public `tile.openstreetmap.org` usage:** Suitable only for low-traffic demos; violates OSM Tile Usage Policy if scaled without switching `VITE_TILE_URL` to a dedicated tile host / PMTiles.
7. **Low — External geocoding privacy & rate risk:** `Photon` / `Nominatim` receive user search text via backend proxy; consider adding a `Cache-Control` header & query-length/character sanitization.
8. **Low — Local SQLite reports visible publicly via `GET /api/v1/reports`:** Anyone can list recent pending report notes — warn users strongly not to enter PII (already done), and consider redacting exact notes or restricting pending queue listing to authenticated moderators before public launch.
9. **Low — Version drift:** Local Python is **3.15.3** & Node **26.15.1**, while `Dockerfile` and `ci.yml` pin Python **3.12** & Node **20** (works locally, needs verification inside Python 3.12 CI).

---

## 7. Performance, UX, Accessibility & Error Handling

- **Measured routing performance (verified earlier):**
  - Demo graph (`20` nodes, `73` edges): **`p50 = 1.24 ms / p95 = 2.17 ms`** (36 OD pairs, 0 errors).
  - Real OSM drive graph (`9,634` nodes, `25,185` edges): **`37.6 ms`** index build, **`693.9 ms`** warm comparison (**2.26× faster** than initial `1,570.5 ms` NetworkX Dijkstra baseline; >4× under NFR-01 `<= 3 s` target).
- **Bundle size (verified earlier):** `dist/assets/index-*.js` **`431.35 kB`** (`132.43 kB` gzipped), CSS `27.79 kB` (`9.17 kB` gzipped).
- **Map UX:** Fixed desktop height collapse + CARTO watermark; verified `860 × 739 px` live OpenStreetMap tiles with 0 console errors.
- **Error handling:** Consistent `{ error: { code, message } }` JSON envelope, `422`/`404`/`429`/`503` codes, inline form errors, retry buttons, and dated IndexedDB offline fallback.
- **Gaps:**
  - Real OSM `walk` graph (`19,470` edges) latency not yet benchmarked.
  - `load_snapshot()` loads `11.28 MB` JSON synchronously at startup (`295 ms` locally; verify memory under Render Free `512 MB` when both drive + walk graphs load together — total ~`20 MB` JSON expands substantially in Python dicts/NetworkX!).
  - Missing **React Error Boundary** around `<App />` or `<RouteMap />`.
  - Some strings in modals/audit form are still English-only when `MR`/`HI` is selected.
  - `frontend/src/App.jsx` lacks an explicit `abortController` on `compareRoutes()` if a user rapidly clicks/retries.

---

## 8. Testing Gaps

| Test Layer | Current State | Missing |
| --- | --- | --- |
| **Backend Unit & API (`pytest`)** | **29 tests** (`test_carre`, `test_routing`, `test_api`, `test_phase1–4`, `test_hardening`) | Test DB isolation (`tmp_path` fixture so dev SQLite isn't polluted), coverage % (`pytest-cov`), Postgres/PostGIS integration test, Upstash Redis mock test, Turnstile positive-token mock, `429` rate-limit test, `walk` snapshot end-to-end test, `extract_from_pbf.py` test. |
| **Benchmark (`benchmark_od.py`)** | Tests **36 OD pairs** on demo graph | Needs real OSM `drive` + `walk` 30+ OD benchmark script & RSS memory measurement. |
| **Frontend Unit/Component** | **None (0 tests)** | Vitest + React Testing Library for `TripForm`, `RouteCard`, `ReportForm`, `SourceModal`, `ModeratorModal`, i18n switching, and `offlineCache`. |
| **End-to-End (E2E)** | Manual browser subagent checks only | Automated Playwright suite covering mobile `360×800` + desktop `1280×800` flows (Plan → Compare → Why → Limited Evidence → Report → Audit → Support → Moderator). |

---

## 9. GitHub & Deployment Readiness

| Item | Status | Action Needed |
| --- | --- | --- |
| **Git repo (`.git`)** | **Missing** | Run `git init`, review staged files, push to GitHub. |
| **`.gitignore`** | **Needs update** | Add `cache/` (5.36 MB OSMnx HTTP cache!) and `data/runtime/`. |
| **`.dockerignore`** | **Missing** | Add `.dockerignore` excluding `.venv`, `node_modules`, `cache`, `.git`, `data/runtime/saferoute.sqlite`, `frontend/dist`. |
| **`render.yaml` & `Dockerfile`** | Ready (demo mode) | Add note/strategy for hosting `osm_csn_drive.json` + `osm_csn_walk.json` (excluded from Git by `data/runtime/`). |
| **GitHub Actions (`ci.yml`)** | Ready | Add `pytest-cov`, Python `requirements.lock`, and test DB isolation env var (`SQLITE_PATH`). |
| **Runtime RAM check** | Unmeasured | Measure RSS memory on `drive` + `walk` graphs together before deploying on Render Free `512 MB`. |
| **Real `saferoute.sqlite` cleanup** | Polluted | Delete test rows/file and isolate pytest DBs before demoing. |

---

## 10. Prioritized Improvement Roadmap (Awaiting Approval)

### P0 — Must Fix Before Hackathon / Public Demo (1–2 Days)
1. **Isolate `pytest` DB fixture (`tmp_path`)** and reset polluted `data/runtime/saferoute.sqlite`.
2. **Repo hygiene:** Update `.gitignore` (add `cache/`), create `.dockerignore`, remove dead `frontend/src/i18n/translations.js`, remove unused `found_any_in_ring`, and initialize Git + first clean commit.
3. **Verify real `osm_csn_walk.json` end-to-end** (`30+` OD benchmark + RSS memory check for `drive` + `walk` together against 512 MB limit).
4. **Fix `GET /api/v1/data/status` vs. `/routes/compare` weather clarity** (report snapshot vs. runtime weather confidence transparently) + memoize `t` in `App.jsx` + add React Error Boundary.
5. **Restrict/clean `GET /api/v1/reports` note exposure** (return anonymized summary publicly, full details only in `/admin/reports`) and add `AbortController` to `compareRoutes`.
6. **Add clean `LICENSE` file**, pin backend lockfile (`pip freeze` / `requirements.lock`), and add `data/runtime/osm_facilities.json` via Geofabrik `.osm.pbf` (`scripts/extract_from_pbf.py`).

### P1 — Real-World Pilot Readiness (1–2 Weeks)
7. **Run 1-week Campus Field Audit** (5–10 volunteers) across Dr. BAMU, Jalna Rd, CIDCO, Kranti Chowk, and Railway Station Rd (daytime surface + night lighting) → approve & publish real verified snapshot.
8. **Deploy live cloud stack** (Render Free + Cloudflare Pages + **Supabase/Neon PostGIS** + **Upstash Redis** + **Sentry** + **UptimeRobot**) and verify Postgres/PostGIS & Redis integrations live.
9. **Add Cloudflare Turnstile widget** to `ReportForm.jsx` matching backend `TURNSTILE_SECRET_KEY`.
10. **Finish remaining i18n keys** in `ReportForm`, `ModeratorModal`, `SourceModal`, `PrivacyModal`, and validation messages.
11. **Add Moderator RBAC / reviewer attribution** + `reviewer_note` UI input + publish confirmation modal.
12. **Add Vitest + Playwright E2E test suite** (including `360×800` viewport assertions) and `pytest-cov` in CI.
13. **Switch production map tiles** from `tile.openstreetmap.org` to Protomaps PMTiles (Cloudflare R2) or MapTiler/Stadia via `VITE_TILE_URL`.

### P2 — Post-Pilot Scale & Calibrated ML (Weeks 3+)
14. **Acquire lawful geocoded incident data** (MoRTH / `iRAD`/`eDAR` MOU / State Police blackspot extracts) and ingest via `scripts/ingest_incidents.py` with traffic-volume normalization.
15. **Train & evaluate calibrated ML weights** (`scripts/train_calibrated_model.py`) **only after** `>= 100` real labeled observations exist; require spatial + temporal holdout Brier beats baseline + bias audit sign-off.
16. **Add photo upload & edit/correction flow** for field audits + scheduled GitHub Actions weather/snapshot rebuilds to R2/Supabase Storage.
17. **Self-host Valhalla / GraphHopper** if expanding beyond a single city (>100k edges).
18. **Complete PRD §7 Launch Gate:** ≥ 8 consenting user usability study (target ≥ 7/8), manual screen-reader accessibility audit, and formal dataset license review.
