# Security Audit — SafeRoute AI v2.0

**Audit Date:** 2026-12-22  
**Branch:** `feature/v2-evidence-aware-routing` (HEAD `6d3d87e`)  
**Status:** Release Candidate — **Conditional Go** (pending local `.env` `DATABASE_URL` URL-encoding, live Supabase RLS verification, and production Turnstile keys).

---

## 1. Authentication & JWT Validation
- **Primary mechanism:** Supabase Auth asymmetric JWKS verification (`ES256` / `RS256`) implemented in `backend/app/auth.py`.
- **Verified checks:** Signature, `kid` presence, `exp`, `iss`, `aud`. Rejects `alg: none` and prevents HS256 downgrade when `SUPABASE_JWT_SECRET` is blank.
- **JWKS outage & transport security:** Fails closed (`503`) on JWKS outage; enforces HTTPS for JWKS URLs in production (`test_jwks_auth.py` — 3/3 passed).
- **Live JWKS check:** Supabase project JWKS endpoint previously confirmed `HTTP 200`, `1` key (`ES256`).
- **Action required (local/prod):** Blank legacy `SUPABASE_JWT_SECRET` in local `.env` once strict `ES256`-only enforcement is desired.

## 2. Role-Based Authorization (RBAC) & Anti-Escalation
- **Roles:** Guest (read/compare routes), `user` (own profile/contacts/locations, submit & confirm hazards), `moderator` / `admin` (review/transition hazards, audit log, snapshot publish).
- **Authoritative role resolution:** Backend always loads role from the database (`ensure_user_profile`), never from client-editable JWT metadata.
- **Break-glass key disabled by default:** `ENABLE_BREAK_GLASS_KEY=false` in `config.py`. Rejects emergency key auth when disabled (`test_v2_phase1.py` passed).
- **Client-side tampering protection:** Strict Pydantic `ConfigDict(extra="forbid")` on `/api/v1/me`, `/api/v2/hazards`, `/api/v2/hazards/{id}/confirm`, `/api/v2/hazards/{id}/transition`, `/api/v2/evidence/evaluate`, and `/api/v2/routes/plan`. Injecting `role`, `trust_score`, `status`, or `verified` returns `422`.
- **Hazard anti-abuse (Phase 4):** Blocks self-confirmation (`403 SELF_CONFIRMATION_FORBIDDEN`), duplicate confirmation (`409 ALREADY_CONFIRMED` + `UNIQUE(hazard_id, user_id)`), and terminal-state reactivation (`409 INVALID_STATE_TRANSITION`).

## 3. Database Security & Row Level Security (RLS)
- **Migration 002** (`user_profiles`, `emergency_contacts`, `saved_locations`, `hazard_reports`, `moderation_events`): anti-escalation trigger and RLS enabled (awaiting live verification once `DATABASE_URL` `@` encoding is fixed).
- **Migration 003** (`003_road_segment_evidence.sql`, **preview only — not executed**): RLS restricts reads of unverified community evidence and restricts writes to `moderator`/`admin`.
- **Migration 004** (`004_hazard_trust_and_verification.sql`, **preview only — not executed**): RLS enforces `submitted_by = auth.uid()`, `status = 'pending'`, blocks self-confirmation in `hazard_confirmations`, restricts updates and `hazard_audit_log` reads to `moderator`/`admin`.
- **Dialect guard:** `db.py` checks `to_regclass('auth.users') IS NOT NULL` and fails fast instead of silently falling back to SQLite/mock when `DATABASE_URL` is configured.

## 4. Secret & Dependency Protection
- **Tracked files audit:** Verified via `git ls-files` — zero `.env`, `.sqlite`, `.bak`, or `service_role` files tracked in Git.
- **Frontend bundle:** Uses only `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY`, `VITE_TURNSTILE_SITE_KEY`, `VITE_API_BASE_URL`, `VITE_TILE_URL`. Never exposes `service_role` or `TURNSTILE_SECRET_KEY`.
- **HTTP security headers:** `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy: geolocation=(self)`, and HSTS in production (`test_phase4.py` passed).
- **XSS safety:** `RouteMap.jsx` sanitizes popup text via `escapeHtml()`.
- **Privacy redaction:** Public `GET /api/v1/reports` and `GET /api/v2/hazards` redact free-text `note` and `submitted_by`.
- **Frontend dependency audit:** `npm audit --json` → **`0 vulnerabilities`** (`prod: 20`, `dev: 111`, `total: 130`).
- **Python dependency audit:** `pip check` → **`No broken requirements found.`**
- **Bot protection:** `backend/app/services/turnstile.py` enforces SHA-256 single-use replay protection and rejects official Cloudflare test keys in production.

## 5. Open Security Items Before Public Launch
| Priority | Item | Status |
|---|---|---|
| **P0** | URL-encode two literal `@` characters in local `.env` `DATABASE_URL` password (`@` → `%40`) | **User action required** |
| **P1** | Review and execute migrations `003` and `004` against Supabase staging DB and verify live RLS policies | Pending approval |
| **P1** | Configure live Cloudflare Turnstile sitekey/secret key (currently unset locally) | Pending credentials |
| **P1** | Configure Upstash Redis REST credentials for distributed multi-instance rate limiting | Pending credentials |
| **P2** | Configure Sentry DSN (`send_default_pii=False`) for production error tracking | Optional |
| **P2** | Set strict production `CORS_ORIGINS` (no wildcard `*`) | Deployment config |
