# SafeRoute AI v2.0 — Phase 1 Changed Files

**Branch:** `feature/v2-evidence-aware-routing`  
**Date:** 22 December 2026

## Modified Existing Files
| File | Purpose |
| --- | --- |
| `backend/requirements.txt` | Explicitly declared `python-dotenv>=1.0.0`. |
| `backend/app/config.py` | Root `.env` loading via `load_dotenv(..., override=False)` before `Settings` initializes; added `auto_run_migrations` and `enable_break_glass_key=false`. |
| `backend/app/data/db.py` | Added Supabase vs. generic Postgres dialect guard (`to_regclass('auth.users')`), `auto_run_migrations` flag, and strict fail-fast behavior (no silent mock fallback). |
| `backend/app/data/loader.py` | Added `PRESERVED_OSM_TAGS` and `_extract_osm_tags()` preserving all 12 OSM attributes (`highway`, `surface`, `smoothness`, `lit`, `maxspeed`, `lanes`, `sidewalk`, `incline`, `access`, `oneway`, `bridge`, `tunnel`) with missing values as `None`. |
| `backend/app/main.py` | Passed `auto_run_migrations` to `create_database()`. |
| `backend/app/auth.py` | Enforced `ENABLE_BREAK_GLASS_KEY` gate (default OFF) + `SECURITY AUDIT` log warning on break-glass usage. |
| `backend/app/routers/reports.py` | Delegated Turnstile validation to `backend/app/services/turnstile.py`. |
| `scripts/prepare_graph.py` | Extracted all 12 OSM tags (`lanes`, `sidewalk`, `incline`, `bridge`, `tunnel`, `access`, `maxspeed`, `highway`, `oneway`, `lit`, `surface`, `smoothness`). |
| `frontend/src/components/ReportForm.jsx` | Added `TurnstileWidget` integration (single-use attachment + automatic reset). |
| `frontend/src/context/AuthContext.jsx` | Added Supabase Auth native `captchaToken` passthrough for `signUp`, `signIn`, and `sendPasswordReset`. |
| `frontend/src/components/AuthModal.jsx` | Added `TurnstileWidget` + automatic reset on auth submissions. |
| `frontend/src/components/ModeratorModal.jsx` | Collapsed emergency break-glass key input behind explicit opt-in toggle. |
| `backend/tests/test_phase2.py` | Explicitly enabled `enable_break_glass_key=True` in the break-glass integration test. |
| `.env.example` | Documented `AUTO_RUN_MIGRATIONS`, `ENABLE_BREAK_GLASS_KEY=false`, and Turnstile test/prod guidance. |
| `frontend/.env.example` | Documented public `VITE_TURNSTILE_SITE_KEY` guidance. |
| `README.md` | Referenced v2.0 Phase 1 foundation docs. |
| `CHANGELOG.md` | Recorded v2.0 Phase 1 foundation changes. |

## Newly Added Files
| File | Purpose |
| --- | --- |
| `backend/app/services/turnstile.py` | Server-side Cloudflare Turnstile verification with single-use replay protection and production dummy-key rejection. |
| `frontend/src/components/TurnstileWidget.jsx` | Lightweight React wrapper loading Cloudflare Turnstile with automatic single-use reset and prod dummy-key guard. |
| `backend/tests/test_v2_phase1.py` | Automated tests covering all 5 Phase 1 tasks. |
| `docs/PHASE_1_IMPLEMENTATION_REPORT.md` | Competitor DOCX review, task status, blockers, and stop-gate summary. |
| `docs/PHASE_1_TEST_RESULTS.md` | Exact executed test, build, `.env`, and live probe outputs. |
| `docs/PHASE_1_SECURITY_REPORT.md` | Security controls, break-glass policy, Turnstile setup, and remaining risks. |
| `docs/PHASE_1_CHANGED_FILES.md` | This inventory. |
