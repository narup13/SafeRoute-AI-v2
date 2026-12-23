# Deployment Guide — SafeRoute AI v2.0 (GitHub + Vercel + Render + Supabase)

**Target Free-Tier Stack:**
- **Source Code:** GitHub (push `feature/v2-evidence-aware-routing` first; merge to `main` only after review)
- **Frontend:** Vercel Hobby (React + Vite SPA)
- **Backend:** Render Free Web Service (FastAPI + Uvicorn)
- **Database & Auth:** Supabase Free Tier (PostgreSQL + PostGIS `3.3` + asymmetric `ES256` JWKS Auth)

---

## 1. Exact Configuration Derived From Actual Source Code

### FastAPI Backend Entry Point
- **Module / app:** `backend/app/main.py` → `app` (`app.main:app`)
- **Health endpoint:** `GET /api/v1/health` (lightweight JSON response with graph readiness & node/edge counts)
- **Binding:** `--host 0.0.0.0 --port $PORT --proxy-headers`

### Render Free Web Service (`render.yaml`)
> **Critical:** Keep the **repository root** as Render's Root Directory (do **NOT** set Root Directory to `backend`) because `backend/app/main.py` loads `../data/fixtures/demo_graph_snapshot.json` outside `backend/`.

| Setting | Exact Value |
|---|---|
| **Blueprint file** | [render.yaml](render.yaml) |
| **Runtime** | Python `3.12.7` |
| **Plan** | `free` (`512 MB` RAM) |
| **Root Directory** | *(blank — repository root)* |
| **Build Command** | `pip install --no-cache-dir -r backend/requirements.txt` |
| **Start Command** | `cd backend && uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers` |
| **Health Check Path** | `/api/v1/health` |

#### Render Environment Variables
| Key | Value / Source | Notes |
|---|---|---|
| `PYTHON_VERSION` | `3.12.7` | Set in `render.yaml` |
| `ENVIRONMENT` | `production` | Enforces HTTPS JWKS, disables localhost CORS fallback, blocks Turnstile test keys |
| `DATA_MODE` | `demo` | Set `observed` only when serving a real OSM graph with real evidence |
| `SNAPSHOT_PATH` | `../data/fixtures/demo_graph_snapshot.json` | Tracked in Git (`data/runtime/` is gitignored) |
| `WALK_SNAPSHOT_PATH` | `../data/runtime/osm_csn_walk.json` | Optional; gracefully skipped if absent |
| `FACILITIES_PATH` | `../data/runtime/osm_facilities.json` | Optional; gracefully falls back to snapshot facilities if absent |
| `SQLITE_PATH` | `/tmp/saferoute.sqlite` | Ephemeral fallback only; persistent user/v1 data lives in Supabase PostgreSQL |
| `AUTO_RUN_MIGRATIONS` | `"false"` | Run SQL migrations deliberately via Supabase SQL Editor |
| `ALLOW_LEGACY_HS256_JWT` | `"false"` | **Keep `false`** — blocks compromised legacy HS256 secrets |
| `ENABLE_BREAK_GLASS_KEY` | `"false"` | **Keep `false`** — admin auth uses Supabase RBAC |
| `SUPABASE_JWT_AUDIENCE` | `authenticated` | Matches Supabase access token `aud` |
| `SUPABASE_JWKS_CACHE_TTL_SEC` | `600` | 10-min cache with 60s rotation cooldown refresh |
| `DATABASE_URL` | *(Render Dashboard secret)* | Supabase **Session Pooler** URI (port `5432`), URL-encode special password chars (`@` → `%40`) |
| `SUPABASE_URL` | *(Render Dashboard secret)* | `https://<project-ref>.supabase.co` |
| `SUPABASE_PUBLISHABLE_KEY` | *(Render Dashboard secret)* | Optional backend reference (`sb_publishable_...`) |
| `SUPABASE_SECRET_KEY` | *(Render Dashboard secret)* | Backend-only (`sb_secret_...`), **NEVER** set in Vercel |
| `CORS_ORIGINS` | *(Render Dashboard)* | Exact Vercel HTTPS URL, e.g. `https://saferoute-ai.vercel.app` (no trailing slash, no `*`) |
| `TURNSTILE_SECRET_KEY` | *(Render Dashboard secret)* | Live Cloudflare Turnstile secret (optional until enabled) |
| `UPSTASH_REDIS_REST_URL` | *(Optional)* | Distributed rate limiting across restarts |
| `UPSTASH_REDIS_REST_TOKEN` | *(Optional)* | Distributed rate limiting token |
| `SENTRY_DSN` | *(Optional)* | Error tracking (`send_default_pii=False`) |

### Vercel Hobby Frontend ([frontend/vercel.json](frontend/vercel.json))
| Setting | Exact Value |
|---|---|
| **Framework Preset** | Vite |
| **Root Directory** | `frontend` |
| **Install Command** | `npm ci` |
| **Build Command** | `npm run build` |
| **Output Directory** | `dist` |

#### Vercel Environment Variables
| Key | Value | Notes |
|---|---|---|
| `VITE_API_BASE_URL` | `https://<your-render-service>.onrender.com` | **No trailing slash** |
| `VITE_SUPABASE_URL` | `https://<project-ref>.supabase.co` | Public project URL |
| `VITE_SUPABASE_PUBLISHABLE_KEY` | `sb_publishable_...` | Public key only (**NEVER** `sb_secret_...`) |
| `VITE_TURNSTILE_SITE_KEY` | *(Optional)* | Public Cloudflare Turnstile site key |
| `VITE_TILE_URL` | *(Optional)* | Defaults to `https://tile.openstreetmap.org/{z}/{x}/{y}.png` |

---

## 2. Step-by-Step Deployment Sequence
1. **GitHub:** Review `git status`, verify no `.env` / `.env.txt` / `.sqlite` files are staged, push branch `feature/v2-evidence-aware-routing`, and merge to `main` only after PR review.
2. **Supabase:**
   - Ensure migrations `001` and `002` are applied (already verified live).
   - Review and approve `003_road_segment_evidence.sql` and `004_hazard_trust_and_verification.sql` before running them in SQL Editor.
   - Complete key rotation: keep `ES256` active, revoke legacy HS256 secret, create `sb_publishable_` / `sb_secret_` keys, and add your Vercel HTTPS URL to **Authentication → URL Configuration → Redirect URLs**.
3. **Render:** Connect GitHub repo → **New Blueprint** (reads `render.yaml`) → fill `sync: false` secrets → deploy → verify `https://<render-url>/api/v1/health` returns `200 ok`.
4. **Vercel:** Import GitHub repo → set Root Directory to `frontend` → set the 3 required `VITE_*` env vars → deploy.
5. **Finish CORS:** Copy the live Vercel URL into Render's `CORS_ORIGINS` env var and trigger one Render restart.
6. **Smoke Test:** Verify route comparison (guest), sign in / profile (`/api/v1/me`), sign out, weather, and facilities (`112` SOS).

## 3. Rollback Procedures
- **Backend / Frontend:** Roll back to the previous deployment in Render / Vercel dashboard, or run `git revert <commit>`.
- **Database (only if migrations were executed):** Run the matching `*_rollback.sql` script in `backend/migrations/`.
