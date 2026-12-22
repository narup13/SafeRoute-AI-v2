# SafeRoute AI v2.0 — Phase 1 Security Report

**Branch:** `feature/v2-evidence-aware-routing`  
**Date:** 22 December 2026

---

## 1. Controls Implemented & Verified

| Control | Implementation | Verification |
| --- | --- | --- |
| **Root `.env` loading & precedence** | `load_dotenv(ROOT_DIR / ".env", override=False)` in `config.py`; zero secret values printed. | Unit test + dual-CWD check passed. |
| **No silent DB fallback** | `create_database()` raises immediately if Postgres/Supabase fails (never falls back to SQLite/mock). | Unit test passed (`test_create_database_does_not_silently_fallback_on_failure`). |
| **Break-glass key disabled by default** | `ENABLE_BREAK_GLASS_KEY=false` default; key ignored unless explicitly `true`; logs `SECURITY AUDIT` warning when used; UI input collapsed behind explicit toggle. | Unit test passed (`503` even when `MODERATOR_API_KEY` is populated). |
| **Asymmetric Supabase JWKS (`ES256` / `RS256`)** | Verified live JWKS endpoint responds `HTTP 200`, `1` key, `ES256`. Strict `sig`/`exp`/`iss`/`aud`/`kid` checks; `alg: none` & HS256 downgrade rejected (`401`). | Cryptographic unit tests (`test_jwks_auth.py`) + live JWKS probe passed. |
| **Turnstile replay & test-key protection** | SHA-256 token hash replay cache (`10 min` TTL, bounded `5000` entries), `timeout-or-duplicate` handling (`403`), official Cloudflare dummy secret keys blocked in `ENVIRONMENT=production` (`503`), frontend blocks official dummy site keys in prod builds, single-use widget reset after every submission. | Unit tests (`test_v2_phase1.py`, `test_hardening.py`) passed. |
| **RBAC & privilege escalation prevention** | DB-authoritative `user_profiles.role`; `PATCH /api/v1/me` `extra="forbid"`; `002_users_and_roles.sql` anti-escalation trigger + owner-only RLS for `emergency_contacts` & `saved_locations`. | Unit tests (`test_auth_rbac.py`) passed; live Postgres RLS verification pending DB URL fix. |

---

## 2. Emergency Break-Glass Access Policy
- **Default state:** `ENABLE_BREAK_GLASS_KEY=false` (strictly disabled).
- **When permitted:** Only during a documented incident when Supabase Auth/JWKS is unavailable and administrative review/snapshot publishing is urgently required.
- **Operational requirements:**
  1. Generate a high-entropy token (`>= 32` random bytes). Never commit or expose it to frontend code.
  2. Set `ENABLE_BREAK_GLASS_KEY=true` temporarily via host secret manager.
  3. Every request triggers a `SECURITY AUDIT: Break-glass MODERATOR_API_KEY used` server warning log.
  4. Immediately rotate/clear `MODERATOR_API_KEY` and set `ENABLE_BREAK_GLASS_KEY=false` after the incident closes.

---

## 3. Cloudflare Turnstile Production Setup
1. Create a free Turnstile widget in Cloudflare Dashboard for your production domain (e.g., `saferoute-ai.pages.dev`).
2. Set **`VITE_TURNSTILE_SITE_KEY`** (public site key ONLY) in Cloudflare Pages / `frontend/.env`.
3. Set **`TURNSTILE_SECRET_KEY`** (secret key ONLY) in Render / backend `.env` — **never in `frontend/.env`**.
4. In Supabase Dashboard → **Authentication → Bot and Abuse Protection**, enable **Cloudflare Turnstile** and paste your secret key (frontend already forwards `captchaToken` to Supabase Auth).
5. Official dummy test keys (`1x0000...AA`, `2x0000...AB`, `3x0000...FF`) are strictly for local dev and automatically rejected when `ENVIRONMENT=production` / Vite `PROD` build.

---

## 4. Remaining Security Risks / Action Items
- **Action (Local `.env`):** Blank `SUPABASE_JWT_SECRET` in local `.env` so legacy `HS256` downgrade rejection is enforced even locally (probe reported `LEGACY_JWT_SECRET_SET: True` while live JWKS uses `ES256`).
- **Action (Local `.env`):** URL-encode special characters (`@` → `%40`) in `DATABASE_URL` password so live Supabase SSL/Postgres connectivity and RLS can be verified.
- **Multi-instance replay cache:** Turnstile replay cache is in-memory per process; move redeemed hashes to Upstash Redis (`SET ... NX EX 600`) when scaling to multiple backend replicas.
- **Live RLS test:** Still pending against live Supabase Postgres once `DATABASE_URL` connects cleanly.
