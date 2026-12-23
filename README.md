# SafeRoute AI — NaviSentinels (v2.0 Release Candidate)

Evidence-aware road-risk decision support system comparing fastest, shortest-distance, balanced, and lower-estimated-risk routes with explicit uncertainty, travel-mode profiles, hazard verification, arrival-time forecasts, and road-network emergency accessibility.

> **Product promise:** Compare routes by estimated risk, time, and evidence quality. **Never promise a safe journey or guaranteed emergency response.** Heuristic scores are **not** validated crash probabilities or trained ML predictions.

---

## Implemented Scope (v1.0 + v2.0 Phases 1–6)

### v2.0 APIs (`/api/v2/*`)
- **`POST /api/v2/evidence/evaluate`** *(Phase 1)* — deterministic evidence confidence engine returning separate `base_safety_score`, `evidence_confidence_score`, and `uncertainty_adjusted_score` with 4 quality components (`coverage`, `freshness`, `source_reliability`, `agreement`). Missing/stale data uses neutral prior `0.50` — never zero risk.
- **`POST /api/v2/routes/plan`** *(Phase 2)* — road-segment-level risk optimization via bidirectional A\* or exact Dijkstra (`shortest_distance`, `fastest`, `balanced`, `lower_estimated_risk`), respecting one-way direction, closures, legal access, detour caps, and baseline deltas.
- **`GET /api/v2/routes/profiles` & `POST /api/v2/routes/compare-modes`** *(Phase 3)* — configurable unvalidated heuristic profiles for **Car (`drive`)**, **Motorcycle (`two_wheeler`)**, and **Pedestrian (`walk`)** with factor-level divergence explanations.
- **`/api/v2/hazards/*`** *(Phase 4)* — authenticated 5-state hazard trust lifecycle (`pending`, `verified`, `disputed`, `resolved`, `expired`), geospatial duplicate detection (`150 m`), anti-self/repeat confirmation, provisional urgent warnings (clearly labeled unverified), and moderator audit queue.
- **`POST /api/v2/arrival/assess` & `POST /api/v2/arrival/compare-departures`** *(Phase 5)* — time-dependent Dijkstra using segment arrival times and grid-cached hourly **Open-Meteo** forecasts (`flood_inferred = false`).
- **`POST /api/v2/emergency/assess`** *(Phase 6)* — multi-source directed Dijkstra to mapped hospitals, police stations, and verified assistance locations (`open_status_verified = false`, `guaranteed_response = false`).

### v1.0 APIs (`/api/v1/*`, Backward-Compatible)

- **Backend (`backend/`)** — FastAPI + Pydantic + NetworkX + SQLite:
  - `GET /api/v1/health` — readiness, snapshot ID, model version, data mode.
  - `POST /api/v1/routes/compare` — CARRE risk scoring (`accident_history=0.35`, `road_surface=0.25`, `lighting=0.20`, `weather=0.20`, prior `0.5`), multi-λ Dijkstra candidate search on directed MultiDiGraph, detour cap `0–50%` (default `25%`), confidence `< 60` & coverage-gap suppression (`±15` pts), factor deltas, hotspot segment, GeoJSON `[lon, lat]` output.
  - `GET /api/v1/data/status` — coverage, expired records, provenance, and limitations.
  - `GET /api/v1/facilities` *(P1)* — mapped hospitals & police stations with explicit unverified warning (auto-loads real OSM Overpass data from `data/runtime/osm_facilities.json` when present).
  - `POST /api/v1/reports` & `GET /api/v1/reports` *(P1)* — moderated hazard reports (`202 pending_review`, duplicate detection, rate limiting, no instant reroute).
  - `GET /api/v1/weather/current` *(Phase 1)* — live **Open-Meteo** weather (no API key) with 90-min TTL expiry & stale/unavailable fallback.
  - `GET /api/v1/geocode?q=...` *(Phase 1)* — bounded place-search autocomplete (local landmarks → Photon → Nominatim) with TTL cache & rate limits.
  - `GET /api/v1/landmarks` — demo preset locations for Chhatrapati Sambhajinagar.
  - Multi-mode provisional profiles: `drive`, `two_wheeler` *(beta)*, `walk` *(beta)*.
- **Frontend (`frontend/`)** — React + Vite + Leaflet (all 6 wireframe screens + **EN / मराठी / हिंदी** language toggle, place-search autocomplete, live weather chip, and **Open in Google Maps** turn-by-turn handoff):
  1. Plan your journey (pins, presets, coordinates, optional GPS, detour cap slider, limited-evidence demo toggle).
  2. Compare routes (dashed gray fastest vs. solid teal lower estimated risk, trade-off callout, legends & OSM attribution).
  3. Why this route? (score, confidence, top factor differences, hotspot callout, source details modal).
  4. Limited evidence / degraded states (low-confidence suppression, inline validation, no-route, offline, retry).
  5. Report a hazard *(P1)* (pending review queue, map pin placement, safely-stopped notice).
  6. Nearby support *(P1)* (hospitals & police locations with unverified availability banner and 112 notice).
- **Offline Data Scripts (`scripts/`)**:
  - `build_demo_snapshot.py` — regenerates the Chhatrapati Sambhajinagar synthetic demo snapshot.
  - `prepare_graph.py` — optional OSMnx downloader to swap in a real OpenStreetMap drive graph offline.
- **Tests (`backend/tests/`)**:
  - Unit tests (`test_carre.py`), graph edge-case tests (`test_routing.py`), API integration tests (`test_api.py`), and a 36-OD-pair latency/coverage benchmark (`benchmark_od.py`).

---

## Quick Start (Local Windows)

### 1. Backend
```powershell
cd d:\SafeRouteAI\backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```
Health check: `http://127.0.0.1:8000/api/v1/health`  
Interactive docs: `http://127.0.0.1:8000/docs`

### 2. Frontend (separate terminal)
```powershell
cd d:\SafeRouteAI\frontend
npm install
npm run dev
```
Open: `http://localhost:5173`

### 3. Run Tests & Benchmark
```powershell
cd d:\SafeRouteAI\backend
pytest -v
python -m tests.benchmark_od
```

---

## Free Cloud Deployment (GitHub + Vercel + Render + Supabase)

See [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md), [DEPLOYMENT_READINESS_REPORT.md](DEPLOYMENT_READINESS_REPORT.md), and [SECURITY_CHECKLIST.md](SECURITY_CHECKLIST.md) for the exact free-tier setup:
- **Frontend (Vercel Hobby):** Root Directory `frontend`, config in [frontend/vercel.json](frontend/vercel.json), build `npm run build`, output `dist`, env `VITE_API_BASE_URL`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`.
- **Backend (Render Free Web Service):** Root Directory *(repo root)*, Blueprint in [render.yaml](render.yaml), build `pip install --no-cache-dir -r backend/requirements.txt`, start `cd backend && uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers`, health check `/api/v1/health`.
- **Database & Auth:** Supabase Free Tier (PostgreSQL + PostGIS `3.3` + asymmetric `ES256` JWKS Auth).

## Known Limitations
- Built-in `demo_graph_snapshot.json` is synthetic and illustrative only (`DATA_MODE=demo`).
- Real Chhatrapati Sambhajinagar OSM exports currently have `0%` `lit`/`surface` tag coverage, so risk recommendations are honestly suppressed until real audit/incident data is added.
- All scores are deterministic rule-based heuristics (not validated crash probabilities or trained ML predictions).
- Phase 4 `hazard_reports_v2` currently uses local SQLite until migration `004` is executed and wired to Postgres.
- No municipal authority integration or guaranteed emergency response.

## Architecture Overview
```text
React + Vite + Leaflet (Vercel Hobby)
        │  HTTPS + Bearer Supabase ES256 JWT
        ▼
FastAPI + NetworkX MultiDiGraph (Render Free, 512 MB)
        ├── Evidence Engine (/api/v2/evidence)
        ├── Risk-Aware Router (/api/v2/routes)
        ├── Mobility Profiles (Car / Motorcycle / Pedestrian)
        ├── Hazard Trust Lifecycle (/api/v2/hazards)
        ├── Arrival-Time Open-Meteo Forecast (/api/v2/arrival)
        └── Emergency Accessibility (/api/v2/emergency)
        │
        ▼
Supabase PostgreSQL + PostGIS 3.3 + JWKS Auth (Free Tier)
```

## Screenshots
*(Add final deployed screenshots to `docs/screenshots/` before hackathon/public submission.)*

---

## Attribution & Ethics
- Map tiles: OpenStreetMap contributors (always attributed in-app).
- No raw origin/destination coordinate logging by default.
- Do not infer crime risk from demographics or label neighborhoods unsafe.

## Documentation
- [V2_RELEASE_REPORT.md](V2_RELEASE_REPORT.md) — Final integration & 16-point release audit.
- [TEST_RESULTS.md](TEST_RESULTS.md) — Actual `pytest` (`76/76`), build, `npm audit`, and live Open-Meteo results.
- [BENCHMARK_REPORT.md](BENCHMARK_REPORT.md) — Real OSM graph latency, memory, and baseline comparisons.
- [SECURITY_AUDIT.md](SECURITY_AUDIT.md) — JWT/JWKS, RBAC, RLS, Turnstile, secrets, and dependency audit.
- [DATASET_CARD.md](DATASET_CARD.md) — Dataset provenance, gaps, and licensing.
- [ALGORITHM_LIMITATIONS.md](ALGORITHM_LIMITATIONS.md) — Heuristic assumptions and ML promotion gate.
- [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) — Free hosting, Supabase Auth, migrations & rollback guide.
- [API.md](API.md) — Legacy `/api/v1` endpoint reference.
- [SECURITY.md](SECURITY.md) — Core security controls.
- [CHANGELOG.md](CHANGELOG.md) — Release history.
- [docs/PRIVACY_POLICY.md](docs/PRIVACY_POLICY.md) — Plain-language privacy policy.
- [LICENSE](LICENSE) — MIT License.
