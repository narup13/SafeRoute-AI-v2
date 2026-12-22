# SafeRoute AI v2.0 — Phase 1 Implementation Report

**Branch:** `feature/v2-evidence-aware-routing`  
**Date:** 22 December 2026  
**Prerequisite Reviewed:** `docs/research/SafeRoute_AI_Competitor_Research.docx` (extracted and read in full via Python XML inspection).

---

## 1. Strategic Takeaways from Competitor Research DOCX
- **PRAVITH10:** Uses pickle graph cache, approximates hazard distance in degrees, defaults missing CSVs to empty datasets, and drops timestamps. → SafeRoute AI uses immutable JSON snapshots, metric Haversine/projected distances, explicit source freshness/expiry, and hard exclusion of confirmed closures.
- **Avinash:** Randomly generates synthetic crime incidents and lighting estimates; README formula differs from code. → SafeRoute AI never fabricates risk data and keeps scoring deterministic and documented.
- **Priyank:** Computes length-shortest path first and annotates risk afterward; uses a single test image for CV. → SafeRoute AI optimizes composite CARRE cost *during* Bidirectional A\* path search and leaves missing tags as `None` / unobserved (`q=0`).
- **Positioning & Hypotheses (H1–H4):** Evidence-aware mobility risk decision support for data-scarce Indian roads — prioritizing provenance, uncertainty visibility, independent corroboration, expiry, and mode-specific routing.

---

## 2. Task-by-Task Completion Status

| Task | Status | Summary |
| --- | --- | --- |
| **Task 1: Environment configuration (`load_dotenv`)** | **Completed** | Added `load_dotenv(dotenv_path=ROOT_DIR / ".env", override=False)` in `backend/app/config.py` before `Settings` initializes. Added explicit `python-dotenv>=1.0.0` to `backend/requirements.txt`. Verified loading from both `backend/` and repo root with OS env precedence intact. |
| **Task 2: Supabase database compatibility** | **Completed (Live connection blocked by user `.env` encoding)** | Updated `PostgresPostGISDatabase` in `backend/app/data/db.py` to detect `auth.users` (`to_regclass('auth.users') IS NOT NULL`) — runs `001` + `002` on Supabase Postgres, runs `001` only with explicit warning on generic Postgres/Neon. Added `AUTO_RUN_MIGRATIONS` flag. `create_database()` fails fast with no silent fallback to SQLite/mock. |
| **Task 3: Preserve OpenStreetMap attributes** | **Completed** | Updated `backend/app/data/loader.py` (`PRESERVED_OSM_TAGS`) and `scripts/prepare_graph.py` to preserve all 12 tags (`highway`, `surface`, `smoothness`, `lit`, `maxspeed`, `lanes`, `sidewalk`, `incline`, `access`, `oneway`, `bridge`, `tunnel`). Missing tags strictly remain `None`. |
| **Task 4: Break-glass security** | **Completed** | Added `ENABLE_BREAK_GLASS_KEY=false` default in `backend/app/config.py`. `backend/app/auth.py` rejects `MODERATOR_API_KEY` unless explicitly enabled and logs a `SECURITY AUDIT` warning on every use. `ModeratorModal.jsx` collapses manual emergency input behind an explicit toggle. |
| **Task 5: Cloudflare Turnstile** | **Completed (Awaiting live keys)** | Created `backend/app/services/turnstile.py` with official test-key rejection in `production` (`503 BOT_CHECK_MISCONFIGURED`), single-use SHA-256 replay cache (`403 BOT_CHECK_REPLAYED`), missing/invalid/expired/outage handling. Created `frontend/src/components/TurnstileWidget.jsx` wired into both `ReportForm.jsx` (fastAPI Siteverify, single-use reset) and `AuthContext.jsx`/`AuthModal.jsx` (Supabase native `captchaToken`). |

---

## 3. Unresolved Blockers & Manual Verification Required
1. **Live Supabase DB URL formatting blocker (user action required):**
   - Safe live connectivity probe reported `psycopg.OperationalError: connection to server on socket "@@aws-1-eu-west-1.pooler.supabase.com/.s.PGSQL.5432" failed`.
   - Cause: The password inside local `.env`'s `DATABASE_URL` likely contains an unescaped `@` character (and/or `#`, `/`, `?`). **Fix:** URL-encode `@` as `%40` (without sharing credentials).
   - Until fixed, live Supabase migration verification, signup/login persistence against Postgres, and admin approval flows remain **unverified live**.
2. **Supabase `LEGACY_JWT_SECRET_SET: True` in local `.env`:**
   - Live JWKS probe returned **`200 OK`**, `1` key, algorithm **`['ES256']`**. Removing/blanking `SUPABASE_JWT_SECRET` in local `.env` ensures strict asymmetric-only enforcement (rejecting `HS256` downgrades with `401`).
3. **Cloudflare Turnstile keys not yet set:**
   - `TURNSTILE_SECRET_KEY` and `VITE_TURNSTILE_SITE_KEY` are currently unset. Configure free production Cloudflare Turnstile keys (or official test keys locally only) and enable CAPTCHA inside Supabase Dashboard → Authentication → Bot and Abuse Protection.
4. **Manual UI smoke checks:**
   - Restart backend + frontend via `.\start_dev.ps1` after fixing `DATABASE_URL` URL-encoding, then manually confirm Sign Up → Email Verification → Sign In → Route Search → Hazard Report → Admin Review against live Supabase.

---

**Stop Gate:** Phase 1 implementation is complete. **Awaiting user approval before beginning Phase 2: Evidence-Aware Risk and Confidence Engine.**
