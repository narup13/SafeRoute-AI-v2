# Free Hosting Deployment Guide — SafeRoute AI

Verify current free-tier quotas, sleep policies, and cold-start timings before choosing providers.

## Option A (Recommended): Cloudflare Pages + Render Free

### 1. Push repository to GitHub
```powershell
cd d:\SafeRouteAI
git init
git add .
git commit -m "Initial SafeRoute AI v1.0 (P0 + P1)"
git branch -M main
git remote add origin https://github.com/<your-username>/saferoute-ai.git
git push -u origin main
```

### 2. Deploy Backend on Render (Free Web Service)
1. Go to [https://render.com](https://render.com) → **New +** → **Blueprint** (or **Web Service**).
2. Connect your GitHub repository — `render.yaml` is already configured!
   - **Root Directory:** repo root (leave blank)
   - **Build Command:** `pip install -r backend/requirements.txt`
   - **Start Command:** `cd backend && uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - **Health Check:** `/api/v1/health`
3. Wait for deploy and copy your backend URL (e.g. `https://saferoute-ai-api.onrender.com`).
4. *Note:* Render's free tier spins down after ~15 min idle (30–60 s cold start on first request). Because our demo snapshot is bundled as a compact JSON file and OSMnx is kept strictly offline in `scripts/`, runtime memory stays well inside the 512 MB limit.

### 3. Deploy Frontend on Cloudflare Pages (Free)
1. Go to [https://dash.cloudflare.com](https://dash.cloudflare.com) → **Workers & Pages** → **Create** → **Pages** → **Connect to Git**.
2. Select your repository with these build settings:
   - **Framework preset:** `Vite`
   - **Root directory:** `frontend`
   - **Build command:** `npm run build`
   - **Build output directory:** `dist`
   - **Environment variable:** `VITE_API_BASE_URL` = `https://saferoute-ai-api.onrender.com` *(no trailing slash)*
3. Deploy and copy your Cloudflare Pages URL (e.g. `https://saferoute-ai.pages.dev`).

### 4. Lock down CORS on Render
Back in Render → **Environment** → update `CORS_ORIGINS` to:
```
https://saferoute-ai.pages.dev,http://localhost:5173
```
Trigger a quick redeploy. Done!

---

## Option B: Vercel (Frontend) + Hugging Face Spaces (Backend Docker)
- **Vercel:** Import `frontend/`, set `VITE_API_BASE_URL`, deploy.
- **Hugging Face Spaces:** Create a Docker Space using `backend/Dockerfile` (gives more RAM if you later expand to a large real OSM city graph). Note: free Spaces are public and sleep after inactivity.

---

## Swapping in a Real OpenStreetMap Road Graph (Offline)
```powershell
cd d:\SafeRouteAI
.\backend\.venv\Scripts\python.exe scripts\prepare_graph.py --mode drive --output data\runtime\osm_csn_drive.json
```
Then set `SNAPSHOT_PATH=../data/runtime/osm_csn_drive.json` in your `.env` or hosting environment variables.
*(Missing `lit`, `surface`, and `accident_history` data stay unobserved `q=0`, so CARRE honestly shows low confidence and suppresses lower-risk badges until real data is joined.)*

## Phase 2: Persistent Storage (Supabase / Neon PostgreSQL + PostGIS) & Moderator Queue
1. Create a free **Supabase** or **Neon** PostgreSQL database.
2. Run [001_postgis_hazard_reports.sql](../backend/migrations/001_postgis_hazard_reports.sql) in the database SQL Editor (or let FastAPI auto-run it on boot).
3. Generate a strong moderator secret:
   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   ```
4. Set environment variables on your backend host (e.g. Render):
   - `DATABASE_URL` = `postgresql://postgres:<password>@<host>:5432/<db>?sslmode=require`
   - `MODERATOR_API_KEY` = `<generated-secret>`
   - `PUBLISHED_SNAPSHOTS_DIR` = `../data/runtime/snapshots`
5. Open **Moderator** in the app footer, paste your `MODERATOR_API_KEY` (kept in memory only), approve/reject pending reports, and click **Publish verified snapshot** to merge approved, unexpired reports into a new versioned snapshot JSON and hot-reload routes live.

## Supabase Auth & Migration `002_users_and_roles.sql`
1. In your free **Supabase** project dashboard → **Authentication → Providers**, keep **Email** enabled (enable **Confirm email** for verification).
2. In **Authentication → URL Configuration**, add your local (`http://localhost:5173`) and deployed frontend URL to **Site URL / Redirect URLs** (required for email verification and password reset links).
3. In **SQL Editor**, run migrations in order:
   - First: [001_postgis_hazard_reports.sql](../backend/migrations/001_postgis_hazard_reports.sql)
   - Second: [002_users_and_roles.sql](../backend/migrations/002_users_and_roles.sql)
4. Set environment variables:
   - **Backend (Render / local `.env`):** `DATABASE_URL`, `SUPABASE_URL` *(auto-derives `SUPABASE_JWKS_URL` = `${SUPABASE_URL}/auth/v1/.well-known/jwks.json` and `SUPABASE_JWT_ISSUER` = `${SUPABASE_URL}/auth/v1`)*, `SUPABASE_JWT_AUDIENCE=authenticated`. **Leave `SUPABASE_JWT_SECRET` blank** for modern asymmetric (`ES256` / `RS256`) Supabase signing keys.
   - **Frontend (Cloudflare Pages / `frontend/.env`):** `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY` *(PUBLIC anon key ONLY — NEVER put `service_role` key in frontend!)*.
5. Bootstrap your first **admin** manually (after signing up once in the UI):
   ```sql
   UPDATE public.user_profiles SET role = 'admin' WHERE id = '<your-auth-user-uuid>';
   ```
   *(Assign `'moderator'` similarly for future moderators.)*

### Rollback Procedure (Emergency Only)
1. Take a full PostgreSQL backup/snapshot first (`pg_dump` or Supabase dashboard backup).
2. Run [002_users_and_roles_rollback.sql](../backend/migrations/002_users_and_roles_rollback.sql) in the SQL Editor (removes RLS policies, triggers, `submitted_by`, `reviewer_id`, `saved_locations`, `emergency_contacts`, and `user_profiles`).
3. Code rollback: `git checkout main` (or revert the branch merge) and redeploy.
