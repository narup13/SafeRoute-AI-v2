# SafeRoute AI — NaviSentinels (v1.0 Demo)

Confidence-aware road-risk decision support system comparing fastest vs. lower-estimated-risk routes with explicit trade-offs, evidence confidence, detour caps, and uncertainty suppression.

> **Product promise:** Compare routes by estimated risk, time, and evidence quality. **Never promise a safe journey.** All built-in demo values are synthetic fixtures — not real crash, pothole, or lighting observations.

---

## Included Scope (P0 + P1)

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

## Free Hosting Deployment

See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for step-by-step instructions to deploy:
- **Frontend:** Cloudflare Pages (or Vercel / Netlify) — free HTTPS static hosting.
- **Backend:** Render (Free Web Service) or Hugging Face Spaces (Docker) — free Python hosting.

---

## Attribution & Ethics
- Map tiles: OpenStreetMap contributors (always attributed in-app).
- No raw origin/destination coordinate logging by default.
- Do not infer crime risk from demographics or label neighborhoods unsafe.

## Documentation
- [API.md](API.md) — Complete `/api/v1` endpoint reference (guest, `/me`, `/admin`).
- [SECURITY.md](SECURITY.md) — Supabase JWT verification, RBAC, RLS & privacy controls.
- [CHANGELOG.md](CHANGELOG.md) — Release history.
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) — Free hosting, Supabase Auth setup, migrations & rollback.
- [docs/PRIVACY_POLICY.md](docs/PRIVACY_POLICY.md) — Plain-language privacy policy.
- [docs/LAUNCH_GATE_CHECKLIST.md](docs/LAUNCH_GATE_CHECKLIST.md) — PRD §7 usability, accessibility & legal gate.
- [PROJECT_AUDIT.md](PROJECT_AUDIT.md) — Read-only pre-remediation technical audit.
- [docs/V2_BASELINE_AUDIT.md](docs/V2_BASELINE_AUDIT.md) & [docs/V2_IMPLEMENTATION_PLAN.md](docs/V2_IMPLEMENTATION_PLAN.md) — SafeRoute AI v2.0 planning docs.
- [docs/PHASE_1_IMPLEMENTATION_REPORT.md](docs/PHASE_1_IMPLEMENTATION_REPORT.md) — v2.0 Phase 1 foundation report, [tests](docs/PHASE_1_TEST_RESULTS.md), [security](docs/PHASE_1_SECURITY_REPORT.md), and [changed files](docs/PHASE_1_CHANGED_FILES.md).
- [LICENSE](LICENSE) — MIT License.
