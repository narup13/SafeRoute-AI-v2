# Changelog — SafeRoute AI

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
