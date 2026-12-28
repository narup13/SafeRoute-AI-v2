# SafeRoute AI v2.0 — Route Deduplication & Evidence Regression Test Report

- **Date:** 2026-12-28
- **Python Environment:** `backend/.venv312` (`Python 3.12.10`, `pytest-9.2.0`)
- **Frontend Build:** `vite v6.4.6` (`npm run build` in `frontend/`)
- **Test Isolation:** Confirmed via `backend/tests/conftest.py` (`SQLITE_PATH` → temp dir, `DATABASE_URL=""`, `ENABLE_LIVE_WEATHER="false"`). Zero production Supabase writes.

---

## 1. Test Execution Summary

| Suite | Command | Result |
| --- | --- | --- |
| Backend full pytest suite (85 existing + 11 new) | `.\.venv312\Scripts\python.exe -m pytest -v --tb=short` (in `backend/`) | **`96 passed, 1 warning in 92.88s (0:01:32)`** (exit `0`) |
| 36-pair OD benchmark | `.\.venv312\Scripts\python.exe -m tests.benchmark_od` (in `backend/`) | **`36` tested (`valid=36, errors=0`), `15` lower-risk recommended (`41.7%`), `21` no eligible alt, `-28.2%` median exposure change (synthetic demo), `5.63 ms / 8.90 ms` p50/p95** |
| Frontend production build | `npm run build` (in `frontend/`) | **`✓ built in 7.75s`** (`1673 modules transformed`, exit `0`) |
| Browser integration / E2E tests | Checked `frontend/package.json` | **Missing coverage** — no Playwright, Cypress, or Vitest scripts installed |
| Secret & PII scan (7 modified source/test files) | Local regex scan | **`{}`** (0 hits; untracked smoke scripts excluded) |

Only pytest warning: upstream `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead.`

---

## 2. New Regression Tests (`backend/tests/test_evidence_pipeline_dedup.py` — 11 Tests)

| Test | Scenario Covered | Result |
| --- | --- | --- |
| `test_zero_evidence_neutral_prior_and_no_recommendation` | Zero observations → neutral prior `50.0`, `conf=0.0`, `unknown_distance_share=1.0`, `insufficient_evidence`, `recommended_alternative=None`, fastest/balanced/lower-risk identical | `PASSED` |
| `test_partial_regional_weather_overlay_works_on_empty_base_and_caps_confidence` | Live weather applied to all edges even when `base_evidence={}`; 20% single-factor coverage stays `insufficient_evidence` and caps confidence strictly `< 40.0` | `PASSED` |
| `test_verified_stale_and_conflicting_evidence_behaviors` | Verified full coverage → `sufficient` (`>=60`); expired observation → `stale` & prior `50.0` (never `100`); conflicting `0.1` vs `0.9` → `conflict_factors` flagged & not `sufficient` | `PASSED` |
| `test_deduplicate_identical_and_distinct_routes` | 3 identical + 1 distinct → `2` distinct physical routes with combined labels, deterministic SHA-256 `path_signature`, `duplicate_of_kind="fastest"`; 4 distinct → `0` duplicates | `PASSED` |
| `test_no_eligible_safer_alternative_when_detour_exceeds_cap` | Excessive detour marked `eligible_within_cap=False`, `recommended_alternative=None` | `PASSED` |
| `test_mode_access_restrictions_car_motorcycle_walk` | `motorway` blocked for walk, `footway` blocked for drive/two-wheeler, `residential` allowed for two-wheeler, `access=private` blocked for all | `PASSED` |
| `test_coordinate_only_hazard_snaps_within_tolerance_only` | Coordinate-only hazard matches unique edge within `100 m` (returns `None` far away); emits unverified provisional warning | `PASSED` |
| `test_ambiguous_parallel_flyover_opposing_and_mode_snapping` | Parallel roads, opposing one-way carriageways, and flyover/bridge conflicts all return `status="ambiguous"`, `edge_id=None` (never auto-assigned); mode filter skips `footway` for `drive` | `PASSED` |
| `test_weather_overlay_unavailable_and_stale_preserves_fresher_edge` | `unavailable` never fabricates weather; `stale` regional cache fills missing edges without overwriting higher-quality edge-level weather | `PASSED` |
| `test_deduplication_preserves_distance_time_geometry_and_risk` | Deduplication leaves `travel_min`, `distance_km`, `geometry`, `exposure_risk_min`, `score`, and `confidence` unchanged | `PASSED` |
| `test_real_osm_pilot_reproduces_two_distinct_paths_and_honest_api_fields` | Real `osm_csn_drive.json.gz` BAMU→CIDCO produces `85`-edge vs `106`-edge paths and `recommended_alternative=None`; API returns `weather_status`, `distinct_routes`, `route_dedup_summary`, `safety_comparison_available` | `PASSED` |

All **85** pre-existing backend tests continued to pass with zero regressions.

---

## 3. Frontend Verification

`npm run build` output:
- `dist/index.html 0.79 kB | gzip: 0.45 kB`
- `dist/assets/index-IicUmDsu.css 32.83 kB | gzip: 9.98 kB`
- `dist/assets/index-CCTc_Jm1.js 716.43 kB | gzip: 206.72 kB`
- Note: Existing Rollup chunk-size notice (`>500 kB`) is unchanged and non-fatal.

---

## 4. Missing Coverage & Approval Gate

- **Missing browser test coverage:** No Playwright, Cypress, or Vitest tests exist in `frontend/package.json` (`dev`, `build`, `preview` only). UI changes were verified by production build and code review, not automated browser assertions.
- **No external actions executed:** Changes committed locally only; not pushed to GitHub, migration `003` not executed, production Supabase unmodified, Render/Vercel not deployed.
- **Untracked smoke files excluded:** `saferoute_production_smoke.py` and `saferoute_smoke_results.json` were NOT staged or committed.
