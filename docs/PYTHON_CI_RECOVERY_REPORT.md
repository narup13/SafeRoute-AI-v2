# SafeRoute AI v2.0 — Python Standardization and CI Recovery Report

- **Date:** 2026-12-23
- **Repository:** `https://github.com/narup13/SafeRoute-AI-v2`
- **Branch:** `feature/v2-evidence-aware-routing` (base commit `d388804`)
- **Standardized Python Version:** `Python 3.12.10` (`backend/.venv312`)
- **Preserved Legacy Local Venv:** `Python 3.15.3` (`backend/.venv`, untouched)

---

## 1. Confirmed Root Cause of Backend CI Failure

> **Note on GitHub Actions logs:** The `gh` CLI is not installed in this environment, so remote GitHub Actions logs could not be fetched directly. The backend CI workflow (`.github/workflows/ci.yml`) was reproduced step-for-step locally in a clean Python `3.12.10` virtual environment (`backend/.venv312`) installed strictly from `backend/requirements.txt`.

### Exact failure reproduced under Python `3.12.10`
- **Step:** `pytest -v` in `backend/`
- **Error:** `ERROR collecting tests/test_phase4.py` — `ModuleNotFoundError: No module named 'numpy'`
- **Traceback location:** `backend/tests/test_phase4.py:21` → `scripts/train_calibrated_model.py:28` (`import numpy as np`)
- **Why it passed locally before:** `backend/.venv` (Python `3.15.3`) had `numpy` installed outside `backend/requirements.txt` (from offline tooling), whereas `backend/requirements.txt` and fresh CI/Render installs omit `numpy`.
- **Other scientific imports audit:** Full recursive scan of `backend/app/`, `backend/tests/`, and `scripts/` confirmed `scripts/train_calibrated_model.py` was the **only** file with an eager top-level scientific package import (`numpy`). `scripts/prepare_graph.py` already lazy-imports `osmnx` inside its function.

---

## 2. Fix Applied

Instead of bloating `backend/requirements.txt` (and Render Free's 512 MB runtime/build footprint) with `numpy`, or disabling `tests/test_phase4.py`:

- Updated `scripts/train_calibrated_model.py` to replace `numpy` array operations with pure Python stdlib (`math`, `statistics`) implementing the exact same:
  - Linear-interpolated quantile (`_quantile`) and median (`statistics.median`)
  - L2-regularized logistic regression gradient descent (`fit_logistic_l2`)
  - Clipped sigmoid, Brier score, pairwise ROC-AUC, and normalized CARRE weights summing to `1.0000`
  - Spatial holdout (West 70% → East 30%), temporal holdout (earliest 70% → latest 30%), demographic proxy guardrail, and 4-quadrant geographic missingness/bias audit
- Updated `render.yaml` `PYTHON_VERSION` from `3.12.7` to the exact tested version **`3.12.10`**.
- Kept `backend/.venv312/` ignored in `.gitignore`.

No tests were disabled or weakened. No authentication, RBAC, RLS, or CORS checks were changed. No new packages were added.

---

## 3. Environment & Dependency Verification

- **`backend/.venv` (preserved):** `Python 3.15.3`
- **`backend/.venv312` (CI target):** `Python 3.12.10`
- **`pip check` (`.venv312`):** `No broken requirements found.`
- **Key resolved versions (`.venv312`):**
  - `fastapi==0.168.4`, `starlette==1.11.2`, `uvicorn==0.58.0`
  - `pydantic==2.14.4`, `pydantic_core==2.50.5`
  - `networkx==3.7`, `httpx==0.29.0`, `python-dotenv==1.2.4`
  - `PyJWT==2.15.1`, `cryptography==51.0.1`, `psycopg==3.3.11`, `psycopg-binary==3.3.11`
  - `pytest==9.2.0`

---

## 4. Test Isolation Verification

Verified `backend/tests/conftest.py` before running `pytest`:
- Sets `os.environ["SQLITE_PATH"]` to a temporary directory (`saferoute_pytest_*`).
- Forces `os.environ["DATABASE_URL"] = ""` and `os.environ["ENABLE_LIVE_WEATHER"] = "false"`.
- `autouse` fixture monkeypatches both `app.config.settings` and `app.main.settings` to `tmp_path / "test.sqlite"` with `database_url=""`.

Tests cannot read or modify production Supabase data.

---

## 5. Actual Verification Results

### Before fix (Python `3.12.10`, `.venv312`)
- `pytest -v --tb=short`: failed during collection of `tests/test_phase4.py` (`ModuleNotFoundError: No module named 'numpy'`).
- With `--ignore=tests/test_phase4.py`: `79 passed, 1 warning in 30.62s`.

### After fix (Python `3.12.10`, `.venv312` — matching `.github/workflows/ci.yml`)
1. `.\backend\.venv312\Scripts\python.exe scripts\build_demo_snapshot.py`:
   - `Wrote D:\SafeRouteAI\data\fixtures\demo_graph_snapshot.json (20 nodes, 73 edges, 6 facilities)` (exit code `0`, deterministic — zero git diff).
2. `.\backend\.venv312\Scripts\python.exe -m pytest -v --tb=short` (in `backend/`):
   - **`82 passed, 1 warning in 28.69s`** (exit code `0`).
   - Only remaining warning: upstream `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead.`
3. `.\backend\.venv312\Scripts\python.exe -m tests.benchmark_od` (in `backend/`):
   - `OD pairs tested: 36 (valid=36, errors=0)`
   - `Lower-risk recommended: 15 (41.7%)`
   - `No eligible alt: 21`
   - `Median exposure change: -28.2% (on eligible recommended pairs, synthetic demo)`
   - `Latency p50 / p95: 1.65 ms / 2.86 ms (warm cached graph)`

### Frontend Production Build
- `npm run build` (in `frontend/`):
  - **`✓ 1673 modules transformed.`**
  - `dist/index.html 0.79 kB | gzip: 0.45 kB`
  - `dist/assets/index-IicUmDsu.css 32.83 kB | gzip: 9.98 kB`
  - `dist/assets/index-F5TZP666.js 714.61 kB | gzip: 206.03 kB`
  - **`✓ built in 3.83s`** (exit code `0`).

---

## 6. Render Configuration & Pilot Bundle Verification

Verified `render.yaml`:
- **Root Directory:** repository root (`rootDir` intentionally omitted so `../data/pilot/*.json.gz` resolves correctly from `backend/`).
- **Build command:** `pip install --no-cache-dir -r backend/requirements.txt`
- **Start command:** `cd backend && uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers`
- **Health check:** `/api/v1/health`
- **Python version:** `PYTHON_VERSION: 3.12.10`
- **Security flags:** `AUTO_RUN_MIGRATIONS: "false"`, `ALLOW_LEGACY_HS256_JWT: "false"`, `ENABLE_BREAK_GLASS_KEY: "false"`

Verified tracked real OSM pilot bundle (`data/pilot/`):
- `osm_csn_drive.json.gz`: `878,063` bytes (`9,634` nodes, `25,185` edges, `is_synthetic: false`)
- `osm_csn_walk.json.gz`: `703,699` bytes (`7,028` nodes, `19,470` edges, `is_synthetic: false`)
- `osm_facilities.json.gz`: `1,299` bytes (`20` facilities: 18 hospitals, 2 police stations)
- Total: `1,583,061` bytes (`1.51 MB`). All 3 pre-deployment tests passed under Python `3.12.10`, including `test_compressed_real_osm_pilot_bundle_loads_with_tags_and_facilities` and `test_create_hazard_store_refuses_ephemeral_sqlite_in_production` (`PostgresHazardTrustStore` / `create_hazard_store` fail-fast).

---

## 7. Git Hygiene Check

- `.gitignore` explicitly excludes `backend/.venv312/` (plus `.venv/`, `venv/`, `.env*`).
- `git ls-files` matched only `.env.example` and `frontend/.env.example` for sensitive-name patterns — **no** `.venv312`, `.venv`, `.env`, `.env.txt`, SQLite DBs, or credential files are tracked.

---

## 8. Read-Only Supabase Migration Status (No Migrations Executed)

Live read-only query executed via `backend/.venv312` against `DATABASE_URL`:
- `SELECT 1`: `1`
- `PostGIS`: `3.3 USE_GEOS=1 USE_PROJ=1 USE_STATS=1`

| Migration | Table | Present | RLS Enabled |
| --- | --- | --- | --- |
| `001` | `hazard_reports` | Yes | `True` |
| `001` | `moderation_events` | Yes | `True` |
| `001` | `snapshots` | Yes | `True` |
| `001` | `sources` | Yes | `True` |
| `002` | `user_profiles` | Yes | `True` |
| `002` | `emergency_contacts` | Yes | `True` |
| `002` | `saved_locations` | Yes | `True` |
| `003` | `road_segment_evidence` | **No** | — |
| `004` | `hazard_reports_v2` | **No** | — |
| `004` | `hazard_confirmations` | **No** | — |
| `004` | `hazard_audit_log` | **No** | — |

---

## 9. Modified Files

- `scripts/train_calibrated_model.py` — removed `numpy` dependency using pure Python stdlib math.
- `render.yaml` — pinned `PYTHON_VERSION` to tested `3.12.10`.
- `.gitignore` — added `backend/.venv312/`.
- `docs/PYTHON_CI_RECOVERY_REPORT.md` — this report.

---

## 10. Remaining Blockers Before Cloud Deployment

1. **Remote CI confirmation:** Because `gh` CLI is not available locally, push the commit (after approval) to confirm GitHub Actions passes on `ubuntu-latest` with Python `3.12`. If any *other* remote error appears, share the failed job log.
2. **Render Dashboard settings:** Confirm Render uses Repository Root (blank Root Directory) rather than `backend/`, and that `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, `CORS_ORIGINS`, and `TURNSTILE_SECRET_KEY` are configured in Render.
3. **Database migrations `003` & `004`:** Not yet applied to Supabase. Note that `create_hazard_store()` intentionally **fails fast in production** until migration `004` (`hazard_reports_v2`, `hazard_confirmations`, `hazard_audit_log`) is executed in the Supabase SQL Editor.
4. **Local env hygiene:** Delete the gitignored `.env.txt` backup if no longer needed, migrate `frontend/.env` to `VITE_SUPABASE_PUBLISHABLE_KEY`, and remove leftover `SUPABASE_JWT_SECRET` once asymmetric JWKS rotation is finalized.
