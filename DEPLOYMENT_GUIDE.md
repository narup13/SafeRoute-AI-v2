# Deployment Guide — SafeRoute AI v2.0

**Architecture:** React/Vite SPA (Cloudflare Pages / Vercel / Netlify) + FastAPI Docker/Python Backend (Render / Hugging Face Spaces) + Supabase (Auth + PostgreSQL + PostGIS).

---

## 1. Prerequisites
- Python `3.12` (local dev verified on Python `3.15.3`)
- Node.js `20+`
- Free-tier [Supabase](https://supabase.com/) project (Auth + PostgreSQL + PostGIS)
- Free-tier [Cloudflare Turnstile](https://developers.cloudflare.com/turnstile/) sitekey & secret (optional for local dev; required for public launch)

## 2. Supabase Database Setup & Migrations
1. Enable the `postgis` extension in Supabase SQL Editor (`CREATE EXTENSION IF NOT EXISTS postgis;`).
2. Run migrations **in order** (review each file before executing!):
   1. `backend/migrations/001_postgis_hazard_reports.sql`
   2. `backend/migrations/002_users_and_roles.sql`
   3. `backend/migrations/003_road_segment_evidence.sql` *(preview — approve before running)*
   4. `backend/migrations/004_hazard_trust_and_verification.sql` *(preview — approve before running)*
3. **Important URI escaping:** If your Supabase DB password contains `@`, `#`, `%`, `/`, or `:`, **URL-encode** them in `DATABASE_URL` (e.g., replace `@` with `%40`). Only **one** literal `@` should appear right before the host.
4. **Supabase Auth:** Enable Email/Password auth, set Site URL and Redirect URLs to your deployed frontend HTTPS URL, and enable CAPTCHA protection using Cloudflare Turnstile.
5. **Promote first Admin** (run in Supabase SQL Editor after signing up):
   ```sql
   UPDATE public.user_profiles SET role = 'admin' WHERE id = '<AUTH_USER_UUID>';
   ```

## 3. Environment Variables
### Backend (`.env` locally, host secrets in production)
```env
ENVIRONMENT=production
DATABASE_URL=postgresql://postgres.<ref>:<url_encoded_password>@<host>:5432/postgres
AUTO_RUN_MIGRATIONS=false
SUPABASE_URL=https://<project>.supabase.co
SUPABASE_JWT_AUDIENCE=authenticated
# Leave SUPABASE_JWT_SECRET blank for strict asymmetric ES256/RS256 JWKS verification
SUPABASE_JWT_SECRET=
ENABLE_BREAK_GLASS_KEY=false
CORS_ORIGINS=https://your-frontend.pages.dev
ENABLE_LIVE_WEATHER=true
SNAPSHOT_PATH=../data/runtime/osm_csn_drive.json
WALK_SNAPSHOT_PATH=../data/runtime/osm_csn_walk.json
TURNSTILE_SECRET_KEY=<live_turnstile_secret>
# Optional distributed rate limiting & error tracking:
UPSTASH_REDIS_REST_URL=
UPSTASH_REDIS_REST_TOKEN=
SENTRY_DSN=
```
### Frontend (`frontend/.env` locally, build env in Cloudflare/Vercel)
```env
VITE_API_BASE_URL=https://your-backend.onrender.com
VITE_SUPABASE_URL=https://<project>.supabase.co
VITE_SUPABASE_ANON_KEY=<supabase_anon_key>
VITE_TURNSTILE_SITE_KEY=<live_turnstile_site_key>
VITE_TILE_URL=https://tile.openstreetmap.org/{z}/{x}/{y}.png
```

## 4. Local Startup (Windows)
```powershell
powershell -ExecutionPolicy Bypass -File d:\SafeRouteAI\start_dev.ps1
```
- Backend: `http://127.0.0.1:8000` (`GET /api/v1/health`, `/docs`)
- Frontend: `http://localhost:5173`

## 5. Free Hosting Deployment
### Backend (Render Free Web Service)
- Root directory: `backend`
- Build command: `pip install -r requirements.lock` (or `requirements.txt`)
- Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- Health check path: `/api/v1/health`

### Frontend (Cloudflare Pages / Vercel)
- Root directory: `frontend`
- Build command: `npm ci && npm run build`
- Output directory: `dist`
- Configure SPA fallback (`_redirects` / `vercel.json`).

## 6. Rollback Procedures
- **Application rollback:**
  - `git revert <commit>` or deploy previous container/tag.
  - Per-phase commits on `feature/v2-evidence-aware-routing`:
    - Phase 6: `6d3d87e`
    - Phase 5: `8202580`
    - Phase 4: `635a703`
    - Phase 3: `c990286`
    - Phase 2: `66b27a6`
    - Phase 1 (Evidence Engine): `e160d00`
    - Foundation fixes: `561259e`
- **Database rollback (only if executed):**
  1. `backend/migrations/004_hazard_trust_and_verification_rollback.sql`
  2. `backend/migrations/003_road_segment_evidence_rollback.sql`
  3. `backend/migrations/002_users_and_roles_rollback.sql`
