# Security Checklist — SafeRoute AI v2.0 Deployment

Use this checklist before promoting to production on Vercel + Render + Supabase.

## A. Credentials & Secrets
- [x] Zero `.env`, `.env.txt`, `.sqlite`, `.bak`, or key files tracked in Git (`git ls-files` verified).
- [x] Git history scanned for `eyJhbGciOi`, `sb_secret_`, and `postgresql://postgres.` — zero real secrets found.
- [x] `render.yaml` marks all sensitive variables as `sync: false` (configured only in Render Dashboard).
- [x] Frontend refuses to initialize Supabase if a `sb_secret_...` key is mistakenly placed in `VITE_*` vars.
- [ ] **User action:** Delete untracked `.env.txt` from `D:\SafeRouteAI`.
- [ ] **User action:** Delete deprecated `SUPABASE_JWT_SECRET` from root `.env` after revoking it in Supabase Dashboard.
- [ ] **User action:** Migrate `frontend/.env` from `VITE_SUPABASE_ANON_KEY` to `VITE_SUPABASE_PUBLISHABLE_KEY`.

## B. Authentication & Authorization
- [x] Asymmetric JWKS-only verification (`ES256`, `RS256`) enabled against `SUPABASE_URL/auth/v1/.well-known/jwks.json`.
- [x] `ALLOW_LEGACY_HS256_JWT=false` default rejects any leftover compromised HS256 secret (`401 INVALID_TOKEN_ALG`).
- [x] `alg: none`, missing `kid`, mismatched JWK `algorithm_name`, expired `exp`, wrong `iss`, and wrong `aud` all rejected (`401`).
- [x] JWKS cache TTL tightened to `600 s` with rate-limited single refresh (`60 s` cooldown) for key rotation.
- [x] JWKS endpoint outage fails closed (`503 JWKS_UNAVAILABLE`) and refuses non-HTTPS in production.
- [x] `ENABLE_BREAK_GLASS_KEY=false` by default.
- [x] DB-authoritative RBAC (`user`, `moderator`, `admin`); client-supplied `role`, `trust_score`, `status`, or `verified` rejected (`422 extra="forbid"`).
- [x] Anti-self-confirmation (`403`) and duplicate confirmation prevention (`409` + `UNIQUE`).

## C. Network, Headers, CORS & Abuse Protection
- [x] Production `CORS_ORIGINS` has no localhost fallback and logs warning if empty or `*`.
- [x] Backend security headers: `nosniff`, `DENY`, `strict-origin-when-cross-origin`, `geolocation=(self)`, HSTS in production.
- [x] Frontend `vercel.json` security headers configured.
- [x] XSS protection: `escapeHtml()` used in Leaflet popups (`RouteMap.jsx`).
- [x] Public report/hazard GET endpoints redact free-text `note` and `submitted_by`.
- [x] Turnstile helper blocks official test keys in production and prevents single-use token replay.
- [ ] **User action:** Set live `TURNSTILE_SECRET_KEY` (Render) & `VITE_TURNSTILE_SITE_KEY` (Vercel) and enable Supabase CAPTCHA.
- [ ] **User action:** Set exact Vercel HTTPS URL in Render `CORS_ORIGINS` and Supabase Auth Redirect URLs.
- [ ] **User action:** Configure Upstash Redis REST credentials if scaling beyond 1 Render instance.

## D. Database & RLS
- [x] Migration `002` tables verified live with RLS enabled (`user_profiles`, `emergency_contacts`, `saved_locations`, `hazard_reports`, `moderation_events`).
- [ ] **User action:** Review and approve executing migrations `003_road_segment_evidence.sql` and `004_hazard_trust_and_verification.sql` in Supabase SQL Editor.
- [x] Dependency audits clean: `npm audit` = `0` vulnerabilities, `pip check` = no broken requirements.
