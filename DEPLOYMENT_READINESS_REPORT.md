# Deployment Readiness Report — SafeRoute AI v2.0

**Date:** 2026-12-23  
**Branch:** `feature/v2-evidence-aware-routing`  
**Target Stack:** GitHub + Vercel Hobby + Render Free (`512 MB`) + Supabase Free (PostgreSQL/PostGIS + Auth)  
**Verdict:** **READY FOR STAGING DEPLOY (Pending User Approval to Push/Deploy & Env Hygiene)**

---

## 1. Infrastructure & Code Verification Matrix

| # | Check | Status | Actual Evidence |
|---:|---|---|---|
| 1 | Project structure inspected | **PASS** | FastAPI monolith (`backend/app/`) + React/Vite SPA (`frontend/`) + shared `data/fixtures/` |
| 2 | FastAPI entry point | **PASS** | `backend/app/main.py` → `app` (`app.main:app`) |
| 3 | Production build requirements | **PASS** | `npm run build` clean; `backend/requirements.txt` & `backend/requirements.lock` verified |
| 4 | Dependency integrity | **PASS** | `pip check`: clean; `npm audit`: `0` vulnerabilities |
| 5 | Hardcoded `localhost` removed from prod | **PASS** | Zero `localhost`/`127.0.0.1` in `frontend/src`; `config.py` returns `[]` CORS in `production` when `CORS_ORIGINS` is unset |
| 6 | Frontend API base URL via Vite env | **PASS** | `client.js` uses `import.meta.env.VITE_API_BASE_URL` (empty locally for Vite proxy) |
| 7 | Secure FastAPI CORS | **PASS** | Env-based `CORS_ORIGINS`, `allow_credentials=False`, warns on wildcard `*` or empty prod list |
| 8 | `0.0.0.0` + cloud `$PORT` | **PASS** | `uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers` in `render.yaml` & `Dockerfile` |
| 9 | Lightweight health check | **PASS** | `GET /api/v1/health` returns `{status, graph_ready, node_count, edge_count, data_mode}` |
| 10 | `frontend/vercel.json` | **PASS** | Created with Vite config, SPA rewrite, immutable asset cache, and security headers |
| 11 | `render.yaml` | **PASS** | Updated to free tier, `ENVIRONMENT=production`, `ALLOW_LEGACY_HS256_JWT=false`, `ENABLE_BREAK_GLASS_KEY=false`, all secrets `sync: false` |
| 12 | Sanitized `.env.example` templates | **PASS** | Both `.env.example` and `frontend/.env.example` contain zero secrets and document new publishable/secret keys |
| 13 | `.gitignore` & Git history scan | **PASS** | Deduplicated `.gitignore` excludes `.env`, `.env.*`, `.env.txt`, `test_db_connection.py`, `data/runtime/`, `*.sqlite*`, `*.bak`. History scan found **0** real secrets, JWTs, or DB URIs ever committed. |
| 14 | Supabase JWT / DB / RBAC | **PASS** | Live `SELECT 1` + PostGIS `3.3`, RLS enabled on v1/auth tables, live JWKS `ES256` `200 OK`, forged `HS256` rejected `401` |
| 15 | Linux compatibility & casing | **PASS** | Zero Windows paths in `backend/app` or `frontend/src`; `CASE_SENSITIVE_IMPORT_ISSUES: []` |
| 16 | Render `512 MB` memory budget | **PASS** | `demo_graph_snapshot.json`: **`16.17 MB` cur / `16.34 MB` peak**. Real drive+walk OSM graphs combined: **`158.1 MB` cur / `189.3 MB` peak** (fits safely inside `512 MB`). |
| 17 | Graph caching & API efficiency | **PASS** | `WeakKeyDictionary` `PreparedGraph` cache, `0.1°` Open-Meteo grid cache (29→2 HTTP calls), 600s emergency access TTL cache |
| 18 | Persistence on Supabase vs Render temp FS | **PARTIAL** | v1 hazard reports, profiles, contacts, saved locations persist in **Supabase PostgreSQL**. **Limitation:** Phase 4 `SQLiteHazardTrustStore` (`hazard_reports_v2`) still uses `/tmp/saferoute.sqlite` (ephemeral on Render) until migration `004` is executed and wired to Postgres. |

---

## 2. Important Free-Tier Operational Notes
1. **Render Free cold starts:** Services spin down after 15 minutes of inactivity (~30–60 s cold start on first request).
2. **Real OSM graph on Render:** `data/runtime/` is gitignored, so Render Free deploys with tracked `data/fixtures/demo_graph_snapshot.json` (`20` nodes, `73` edges, `DATA_MODE=demo`). To serve the real Chhatrapati Sambhajinagar OSM graph on Render, either track a small compressed pilot graph or download it during build / from object storage.
3. **v2 hazard persistence:** Execute migration `004_hazard_trust_and_verification.sql` and wire `PostgresHazardTrustStore` before relying on persistent v2 community confirmations across Render restarts.
4. **Action required before pushing:** Delete local untracked `.env.txt`, remove deprecated `SUPABASE_JWT_SECRET` from `.env`, and switch `frontend/.env` to `VITE_SUPABASE_PUBLISHABLE_KEY`.
