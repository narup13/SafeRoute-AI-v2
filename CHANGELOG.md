# Changelog — SafeRoute AI

## [2.0.0-rc1] — 2026-12-22 (`feature/v2-evidence-aware-routing`)
### Added
- **Phase 1 — Evidence-Aware Risk & Confidence Engine (`e160d00`):** `backend/app/risk/evidence_engine.py`, `POST /api/v2/evidence/evaluate`, additive `evidence_summary` on `/api/v1/routes/compare`, `EvidenceConfidenceCard.jsx`, and migration preview `003_road_segment_evidence.sql` (+ rollback). Separate base/confidence/adjusted scores, 4 quality bars (`coverage`, `freshness`, `source_reliability`, `agreement`), neutral prior `0.50` for missing/stale data, and conflict detection.
- **Phase 2 — Risk-Aware Graph Routing (`66b27a6`):** `backend/app/routing/risk_router.py`, `POST /api/v2/routes/plan`, nonnegative composite costs, optimal bidirectional A\* & exact Dijkstra, 4 route objectives (`shortest_distance`, `fastest`, `balanced`, `lower_estimated_risk`), legal access/one-way/mode checks, baseline comparison table, and distinct accessible line styles on `RouteMap.jsx`.
- **Phase 3 — Personalized Mobility Risk (`c990286`):** `backend/app/risk/mobility_profiles.py`, `GET /api/v2/routes/profiles`, `POST /api/v2/routes/compare-modes`, unvalidated heuristic profiles for `Car`, `Motorcycle`, and `Pedestrian`, factor-level cross-mode divergence explanations, and segmented 3-button Vehicle Selector in `TripForm.jsx`.
- **Phase 4 — Hazard Trust & Verification (`635a703`):** `backend/app/services/hazard_trust.py`, `/api/v2/hazards/*` API, 5-state lifecycle (`pending`, `verified`, `disputed`, `resolved`, `expired`), geospatial duplicate detection (`150 m`), anti-self/repeat confirmation, server-side trust score, provisional urgent warnings, updated `ReportForm.jsx` / `ModeratorModal.jsx`, and migration preview `004_hazard_trust_and_verification.sql` (+ rollback).
- **Phase 5 — Arrival-Time Risk Assessment (`8202580`):** `backend/app/services/arrival_risk.py`, `/api/v2/arrival/assess` & `/api/v2/arrival/compare-departures`, grid-cached hourly Open-Meteo forecasts, time-dependent Dijkstra, lead-time uncertainty decay, explicit `flood_inferred=false`, outage/stale fallback, and `ArrivalRiskPanel.jsx`.
- **Phase 6 — Emergency Accessibility (`6d3d87e`):** `backend/app/services/emergency_access.py`, `POST /api/v2/emergency/assess`, multi-source directed Dijkstra to mapped hospitals/police/assistance locations, verified vs. unverified distinction, `open_status_verified=false`, TTL cache, `EmergencyAccessPanel.jsx`, preserving v1 `112` SOS flow.
- **Release Audit Documentation:** `V2_RELEASE_REPORT.md`, `TEST_RESULTS.md`, `BENCHMARK_REPORT.md`, `SECURITY_AUDIT.md`, `DATASET_CARD.md`, `ALGORITHM_LIMITATIONS.md`, `DEPLOYMENT_GUIDE.md`.

### Fixed
- Clear user-facing error message when Vite proxy receives empty `HTTP 500` (backend port `8000` unreachable) and `flex-wrap` header fix preventing Account button clipping (`aa72a6e`).

### Verified
- `76 passed, 2 warnings in 21.39s` (`pytest -v --tb=short`), `npm run build` (`3.44s`), `npm audit` (`0` vulnerabilities), `pip check` (clean), and live Open-Meteo hourly API (`48` slots, `status: live`).

## [2.0.0-phase1] — 2026-12-22 (`feature/v2-evidence-aware-routing`)
### Added
- Root `.env` loading via `python-dotenv` (`override=False`) in `backend/app/config.py`; added explicit `python-dotenv>=1.0.0`.
- Supabase vs. generic PostgreSQL dialect guard (`to_regclass('auth.users')`) and `AUTO_RUN_MIGRATIONS` flag in `backend/app/data/db.py` (no silent fallback to SQLite/mock).
- Preservation of all 12 OSM attributes (`highway`, `surface`, `smoothness`, `lit`, `maxspeed`, `lanes`, `sidewalk`, `incline`, `access`, `oneway`, `bridge`, `tunnel`) in `loader.py` and `scripts/prepare_graph.py` (missing stays `None`).
- `backend/app/services/turnstile.py` with SHA-256 single-use replay cache, expired/invalid handling, and production rejection of official Cloudflare test keys.
- `frontend/src/components/TurnstileWidget.jsx` wired into `ReportForm.jsx` and Supabase Auth (`AuthContext.jsx` / `AuthModal.jsx`).
- Automated test suite `backend/tests/test_v2_phase1.py` (40/40 pytest passing).
- Phase 1 reports: `PHASE_1_IMPLEMENTATION_REPORT.md`, `PHASE_1_TEST_RESULTS.md`, `PHASE_1_SECURITY_REPORT.md`, `PHASE_1_CHANGED_FILES.md`.

### Security
- Disabled emergency break-glass `MODERATOR_API_KEY` by default (`ENABLE_BREAK_GLASS_KEY=false`), logged `SECURITY AUDIT` warnings on use, and collapsed manual key UI behind an explicit toggle.

## [1.1.0-rc1] — 2026-12-22 (`feat/supabase-auth-p0-fixes`)
### Added
- **Supabase Auth integration** (registration, login, logout, email verification status, forgot/reset password, session persistence) via `@supabase/supabase-js` and `AuthContext.jsx` / `AuthModal.jsx`.
- **PostgreSQL + RLS Migration** (`backend/migrations/002_users_and_roles.sql` + companion rollback script) adding `user_profiles`, `emergency_contacts`, `saved_locations`, nullable `hazard_reports.submitted_by`, `moderation_events.reviewer_id`, anti-escalation trigger, and strict RLS policies.
- **FastAPI JWT verification & RBAC** (`backend/app/auth.py`): verifies signature (`HS256` / JWKS `RS256`/`ES256`), `exp`, `iss`, and `aud`; rejects `alg: none`; loads authoritative role strictly from DB.
- **Protected personal API** (`/api/v1/me`, `/me/reports`, `/me/contacts`, `/me/locations`) with `extra="forbid"` anti-escalation validation.
- **P0 fixes:** Isolated `pytest` DB fixture (`conftest.py`), public `GET /api/v1/reports` note redaction, React `ErrorBoundary`, `AbortController` on route comparison, memoized `t` proxy, `.dockerignore`, `cache/` added to `.gitignore`, `LICENSE` (MIT), `backend/requirements.lock`, `SECURITY.md`, and `API.md`.
- **Tests:** Added `backend/tests/test_auth_rbac.py` verifying JWT validation, RBAC matrix, privilege escalation rejection, and cross-user data isolation.

### Changed
- `ModeratorModal.jsx` now uses signed-in `admin`/`moderator` Supabase JWT (retains collapsed break-glass key input for local dev) and adds `reviewer_note` input.
- `GET /api/v1/data/status` clarifies that `overall_avg_confidence` reflects stored snapshot evidence only.
- Removed dead unused `frontend/src/i18n/translations.js` and unused variable `found_any_in_ring`.

## [1.0.0] — 2026-12-21
- Initial modular monolith: CARRE baseline, Bidirectional A* + SpatialNodeIndex, real Chhatrapati Sambhajinagar OSM drive (`25,185` edges) & walk (`19,470` edges) graphs, live Open-Meteo weather, Photon/Nominatim geocoding proxy, `react-i18next` (EN/MR/HI), PWA + IndexedDB offline cache, PostGIS migration 001, calibrated ML trainer pipeline, Turnstile/Upstash/Sentry hooks.
