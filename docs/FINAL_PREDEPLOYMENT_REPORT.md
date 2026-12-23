# Final Pre-Deployment Report — SafeRoute AI v2.0

**Date:** 2026-12-23  
**Branch:** `feature/v2-evidence-aware-routing`  
**Status:** **READY FOR APPROVED MIGRATION 004 + STAGING DEPLOY (Zero Paid Services)**

---

## 1. Summary of Pre-Deployment Fixes Completed
1. **Real-World Compressed OSM Pilot Bundle (`data/pilot/`):**
   - Gzip-compressed the real Chhatrapati Sambhajinagar OSM drive (`0.84 MB`), walk (`0.67 MB`), and Nominatim facilities (`<0.01 MB`, 18 hospitals + 2 police stations) into a **`1.51 MB`** Git-tracked bundle — zero paid storage required.
   - Added native `.json.gz` reading (`gzip.open`) to [loader.py](file:///d:/SafeRouteAI/backend/app/data/loader.py).
   - Updated [render.yaml](file:///d:/SafeRouteAI/render.yaml) to deploy with **`DATA_MODE=observed`** pointing directly to `../data/pilot/*.json.gz`.
   - True OS RSS memory measured: **`138.0 MB`** (drive only) / **`210.3 MB` peak** (drive + walk) — **`~301 MB` headroom** inside Render Free's `512 MB` RAM.
2. **Persistent PostgreSQL/PostGIS V2 Hazard Store:**
   - Added **`PostgresHazardTrustStore`** and **`create_hazard_store()`** in [hazard_trust.py](file:///d:/SafeRouteAI/backend/app/services/hazard_trust.py) (PostGIS `ST_DWithin`, `FOR UPDATE`, `UNIQUE(hazard_id, user_id)`, strict state transitions, audit log).
   - Wired into [main.py](file:///d:/SafeRouteAI/backend/app/main.py). In `ENVIRONMENT=production`, **fails fast** if `DATABASE_URL` is missing or migration `004` is not applied (never silently falls back to ephemeral `/tmp/saferoute.sqlite`!).
3. **Authentication, Security & Hygiene:**
   - `ALLOW_LEGACY_HS256_JWT=false`, `ENABLE_BREAK_GLASS_KEY=false`, JWKS `ES256`/`RS256` with 60s rotation cooldown refresh, frontend `sb_secret_` block, zero real secrets in Git history or frontend bundle.
   - Fixed all 7 `HTTP_422_UNPROCESSABLE_ENTITY` deprecation warnings (pytest warnings reduced from `2` → `1`).
   - Audited `.env.txt` (key names only — contains exposed env keys, gitignored, **delete locally**) and `saferoute run commands.txt` (**clean**, no credentials).

## 2. Companion Reports
- [PRODUCTION_DATA_STRATEGY.md](PRODUCTION_DATA_STRATEGY.md)
- [HAZARD_PERSISTENCE_REPORT.md](HAZARD_PERSISTENCE_REPORT.md)
- [DEPLOYMENT_TEST_RESULTS.md](DEPLOYMENT_TEST_RESULTS.md)
- [DEPLOYMENT_GUIDE.md](../DEPLOYMENT_GUIDE.md)
- [SECURITY_CHECKLIST.md](../SECURITY_CHECKLIST.md)

## 3. Free-Tier Limitations & Deployment Risks
- **Render Free spin-down:** sleeps after 15 min inactivity (~30–60 s cold start on first request).
- **OSM tag sparsity:** real Chhatrapati Sambhajinagar OSM edges currently have `0%` `lit`/`surface` tags; recommendations remain honestly suppressed as `insufficient_evidence` until field audits/licensed datasets are added.
- **Migration 004 gate:** Render Free (`ENVIRONMENT=production`) will intentionally refuse to boot until you approve and execute `backend/migrations/004_hazard_trust_and_verification.sql` in Supabase SQL Editor.
- **External quotas:** OSM tile servers and Nominatim/Open-Meteo have fair-use rate limits; configure a dedicated tile URL if traffic grows.

## 4. Remaining User Actions Before Pushing & Deploying
1. **Approve & run SQL migration `004`** (and optionally `003`) in Supabase SQL Editor per [HAZARD_PERSISTENCE_REPORT.md](HAZARD_PERSISTENCE_REPORT.md).
2. **Local cleanup:** Delete `.env.txt` (contains old env keys), remove deprecated `SUPABASE_JWT_SECRET` from root `.env`, migrate `frontend/.env` to `VITE_SUPABASE_PUBLISHABLE_KEY`, and verify legacy keys/secrets are revoked in Supabase Dashboard.
3. **Configure live Turnstile keys** (optional before staging, required before public launch).
4. **Approve pushing** `feature/v2-evidence-aware-routing` to GitHub and deploying to Render + Vercel.
