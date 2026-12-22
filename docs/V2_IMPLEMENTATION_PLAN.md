# SafeRoute AI v2.0 — Phased Implementation Plan (`V2_IMPLEMENTATION_PLAN.md`)

**Objective:** Incrementally upgrade SafeRoute AI v1.0 (`feature/v2-evidence-aware-routing` @ `41a364c`) into **v2.0** without breaking any working v1.0 functionality, auth guarantees, or UI flows.

**Planning Rule:** Do not begin implementation until this plan is approved. Execute each phase on isolated commits with passing tests before advancing.

---

## Phase 1 — Foundation Fixes, Env Loading & Real Data Artifacts (2–3 days)
**Scope:**
1. Fix `backend/app/config.py` to load `.env` safely via `python-dotenv` (`override=False`) so `start_dev.ps1` and plain `uvicorn` read local env vars automatically.
2. Add DB dialect guard in `backend/app/data/db.py` so `002_users_and_roles.sql` (Supabase `auth.users` triggers/RLS) runs only on Supabase Postgres or via explicit manual migration flag (avoiding failure on plain Postgres/Neon).
3. Update `backend/app/data/loader.py` to preserve `highway`, `oneway`, `maxspeed_kmh`, `osm_tags`, and computed `junction_degree` on `LoadedSnapshot`.
4. Add `ENABLE_BREAK_GLASS_KEY` opt-in flag (default `false` in `production`) in `backend/app/auth.py` and hide manual key box in `ModeratorModal.jsx` unless enabled.
5. Add **Cloudflare Turnstile** widget to `ReportForm.jsx` matching backend `TURNSTILE_SECRET_KEY`.
6. Execute offline Geofabrik extraction (`scripts/extract_from_pbf.py`) once `.osm.pbf` is downloaded to generate real `osm_facilities.json` and enriched `drive`/`walk` snapshots.
7. Execute & verify `001_postgis_hazard_reports.sql` and `002_users_and_roles.sql` against a live free **Supabase** project (staging/dev).

**Acceptance Criteria:**
- Plain `uvicorn` loads `.env` without manual `$env:*` exports.
- Live Supabase signup, email verification, password reset, `ES256` JWKS `/api/v1/me`, RLS isolation (user A vs B), and admin review flow verified end-to-end.
- `osm_facilities.json` populates real Chhatrapati Sambhajinagar hospitals & police stations (with unverified warning).
- Existing `35/35` pytest tests remain green.

**Rollback:** `git revert` phase commits; if DB migration issue occurs, run `002_users_and_roles_rollback.sql` after restoring DB backup.

---

## Phase 2 — Evidence Decay, Structural Priors & Value-of-Information Audits (3–4 days)
**Scope:**
1. Add `backend/app/risk/evidence_v2.py` implementing exponential freshness decay $q(t)$, corroboration weighting, and explicit `evidence_tier` tagging (`observed_direct`, `observed_regional`, `corridor_prior`, `unobserved`).
2. Compute low-quality structural priors (`highway` class, junction degree, underpass/curve flags, `q <= 0.25`) strictly labeled separately from observed evidence.
3. Add `GET /api/v2/coverage` (bounded GeoJSON segment confidence map) and `GET /api/v2/audit/targets` (VoI-ranked un-audited roads).
4. Add `POST /api/v2/audits` structured corridor audit batch endpoint + optional photo-ref hook (Supabase Storage private bucket, moderator-only access).
5. Add Leaflet **Coverage Overlay toggle** and **"Priority Roads to Audit"** layer in React UI.

**Acceptance Criteria:**
- Coverage map renders observed vs. prior vs. unobserved distinctly (never color alone).
- Structural priors alone never lift confidence above `25/100` (cannot trigger false recommendations).
- Freshness decay monotonically lowers `q` over time in unit tests.
- All v1.0 `/api/v1/*` endpoints remain unchanged and passing.

**Rollback:** Feature-flag `ENABLE_V2_EVIDENCE=false` reverts scoring instantly to v1.0 CARRE baseline.

---

## Phase 3 — Exact Pareto / CSP Routing & Temporal Forecasting (4–5 days)
**Scope:**
1. Implement `backend/app/routing/pareto.py` (bounded label-setting Constrained Shortest Path / Pareto frontier) returning up to 4 distinct routes: `fastest`, `balanced`, `lowest_exposure`, `highest_confidence`.
2. Add turn/junction penalties weighted by travel mode (`two_wheeler`, `walk`, `drive`).
3. Add `GET /api/v2/weather/forecast` (next 12 h Open-Meteo precipitation/visibility windows) and `departure_time` forecast selection on `POST /api/v2/routes/compare`.
4. Add multi-route Pareto selector cards + interactive departure-time slider in frontend (`TripForm` / `Compare`).
5. Persist published snapshots to **Cloudflare R2 / Supabase Storage** with SHA-256 checksum manifest (survives Render restarts).

**Acceptance Criteria:**
- Pareto router matches or improves upon v1.0 scalarized λ-search on 100% of test OD pairs.
- Real 25,185-edge OSM drive graph p95 latency stays `<= 3,000 ms` warm (with graceful timeout fallback to v1.0 Bidirectional A\*).
- Combined `drive` + `walk` memory stays comfortably under `512 MB` (measured via RSS / `tracemalloc`).

**Rollback:** Feature-flag `ENABLE_PARETO_ROUTER=false` routes `/api/v2/routes/compare` through v1.0 `_bidirectional_astar`.

---

## Phase 4 — Real Corridor Field Audits & Calibrated Predictive Model (1–2 weeks, human-dependent)
**Scope:**
1. Execute targeted **Campus Field Audits** (5–10 volunteers) across Dr. BAMU, Jalna Rd, CIDCO, Kranti Chowk, and Railway Station Rd (daytime surface + evening lighting).
2. Ingest any lawfully obtained geocoded crash CSV (`scripts/ingest_incidents.py`) with traffic-volume exposure normalization or explicit `exposure_bias` flags.
3. Run `scripts/train_calibrated_model.py` **only after** `>= 100` real labeled observations exist; add bootstrap/conformal uncertainty bounds (`backend/app/risk/predictor.py`) if spatial + temporal holdout Brier beats CARRE baseline.
4. Expose `GET /api/v2/admin/metrics` (coverage %, quadrant bias audit, moderation turnaround, model validation status).

**Acceptance Criteria:**
- `>= 10` priority corridors achieve honest confidence `>= 60/100` with verified evidence.
- 4-quadrant missingness gap audited and documented (zero demographic proxies).
- ML weights promote **only** if `status == "validated"` on real data; CARRE baseline remains instant fallback.

**Rollback:** Clear `CALIBRATED_WEIGHTS_PATH` to revert immediately to deterministic CARRE weights.

---

## Phase 5 — Full QA, i18n Completion, Production Deployment & Launch Gate (3–5 days)
**Scope:**
1. Finish remaining English-only strings in `ReportForm`, `ModeratorModal`, `SourceModal`, `PrivacyModal`, and validation messages (`en`, `mr`, `hi`).
2. Add Vite `manualChunks` splitting (`supabase`, `leaflet`, `react`) to eliminate chunk-size warning.
3. Add **Vitest + React Testing Library** unit tests and **Playwright E2E tests** (`360×800` + `1280×800`).
4. Add `pytest-cov` to GitHub Actions CI + align Python `3.12` / Node `20` versions + add live Postgres/PostGIS service container in CI.
5. Switch production map tiles off `tile.openstreetmap.org` to Protomaps PMTiles (Cloudflare R2) or MapTiler/Stadia via `VITE_TILE_URL`.
6. Complete **PRD §7 Launch Gate:** `>= 8` consenting user usability study (`>= 7/8` success), manual screen-reader/contrast audit, and formal dataset license sign-off.
7. Deploy backend (Render Free / persistent host) + frontend (Cloudflare Pages) + Supabase PostGIS/Auth + Upstash Redis + Sentry + UptimeRobot.

**Acceptance Criteria:**
- Backend (`pytest --cov`), frontend (`vitest`), and E2E (`playwright`) suites green in CI.
- Live staging HTTPS smoke tests passing (including cold-start, offline PWA cache, and JWKS auth).
- Launch Gate checklist fully signed off before public announcement.

**Rollback:** Redeploy previous Git tag / Render release and restore prior snapshot manifest SHA-256.
