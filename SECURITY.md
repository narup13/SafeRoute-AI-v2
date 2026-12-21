# Security Policy — SafeRoute AI

## Supported Versions
| Version | Supported |
| --- | --- |
| v1.0 (`main` / `feat/supabase-auth-p0-fixes`) | Yes |

## Security Architecture
1. **Authentication (Supabase Auth + FastAPI JWT Verification)**
   - Frontend uses **only** `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY`. **Never** expose `SUPABASE_SERVICE_ROLE_KEY` in frontend bundles or public repos.
   - Backend verifies JWT **signature** (`HS256` via `SUPABASE_JWT_SECRET` or `RS256`/`ES256` via cached Supabase JWKS), **expiration (`exp`)**, **issuer (`iss`)**, and **audience (`aud`)**. Unsigned (`alg: none`) tokens are rejected.
2. **Role-Based Access Control (RBAC)**
   - Roles: `guest` (unauthenticated route planning), `user`, `moderator`, `admin`.
   - Authoritative roles are loaded **only** from PostgreSQL/SQLite `user_profiles.role` — client-supplied JWT metadata and request-body `role` fields (`extra="forbid"`) are strictly ignored/rejected.
   - Database trigger `prevent_role_self_escalation()` blocks non-admin role changes.
3. **Row Level Security (RLS)**
   - Enabled on all application tables (`002_users_and_roles.sql`).
   - `emergency_contacts` and `saved_locations` enforce **strict owner-only access (`user_id = auth.uid()`)** — not even moderators or admins can read another user's private contacts or saved places.
4. **Privacy & PII Controls**
   - No raw origin/destination coordinate logging on `/api/v1/routes/compare`.
   - Public `GET /api/v1/reports` redacts free-text notes; full notes are restricted to authenticated `moderator`/`admin` endpoints.
   - Optional Sentry integration sets `send_default_pii=False`.
   - HTTP security headers enabled (`nosniff`, `DENY`, `Referrer-Policy`, `Permissions-Policy`, `HSTS` in production).
5. **Anti-Abuse Controls**
   - Distributed Upstash Redis rate limiting (with in-memory fallback).
   - Optional fail-closed Cloudflare Turnstile verification (`TURNSTILE_SECRET_KEY`).

## Reporting a Vulnerability
Please report security issues privately to the repository maintainers before disclosing publicly. Include reproduction steps and affected endpoint/file without sending real user data or secrets.
