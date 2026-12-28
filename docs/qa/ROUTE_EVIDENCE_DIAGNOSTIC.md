# SafeRoute AI v2.0 — Route Evidence Pipeline Diagnostic

- **Date:** 2026-12-28
- **Workspace:** `D:\SafeRouteAI`
- **Production OD Investigated:** Campus Gate (Dr. BAMU) `(19.9016, 75.3118)` → CIDCO Bus Stand / Cannaught `(19.8775, 75.3575)`
- **Snapshot:** `osm-csn-drive-20261221` (`evidence_version: osm-tags-only-v1`, `is_synthetic: false`)
- **Scope:** Read-only production DB check + local code trace + safe local fixes (no production data modified, not pushed or deployed).

---

## 1. Executive Summary — Proven Root Causes

The `0/100` confidence, `100%` unknown distance share, `50/100` neutral risk proxy, and identical `85`-edge paths for Fastest/Balanced/Lower Estimated Risk are **primarily honest missing-data behavior**, combined with **four real code/UX defects** uncovered during the end-to-end trace:

| # | Finding | Type | Proven Status |
| --- | --- | --- | --- |
| 1 | Real OSM pilot graph (`osm_csn_drive.json.gz`, `25,185` edges) has **0** observed `lit`, `surface`, or `smoothness` tags (`evidence` has `25,185` keys, all `{}`). Walk graph (`19,470` edges) also has **0**. | Real data absence (expected honesty) | **Proven locally** |
| 2 | Live Supabase DB has **0** hazard reports (`hazard_reports=0`, `hazard_reports_v2=0`, `hazard_confirmations=0`, `hazard_audit_log=0`), and `road_segment_evidence` (migration `003`) is **`TABLE_ABSENT`**. | Real data absence (expected honesty) | **Proven read-only** |
| 3 | **Weather overlay bug & silent omission:** `routes_v2.py` iterated only over `base_evidence.items()` (silently dropping weather on snapshots omitting empty edge keys), and emitted **no `weather_status` or warning** when Open-Meteo returned `unavailable`. *(Same `base_evidence.items()` pattern existed in `compare_service.py`.)* | **Real code bug** | **Fixed locally** |
| 4 | **Misleading single-factor confidence inflation:** With **only** regional weather (20% factor weight, `80%` missing), `evidence_engine.py` averaged `freshness=1.0`, `reliability=0.70`, `agreement=0.75` over covered weight only, yielding **`60.8/100`** confidence even though `evidence_status = "insufficient_evidence"` and `unknown_distance_share = 1.0`. | **Real scoring defect** | **Fixed locally** |
| 5 | **Coordinate-only hazard reports skipped:** `build_hazard_evidence_overlay()` ignored every hazard with `edge_id=None`, even though `hazard_reports_v2` permits coordinate-only submissions (`chk_hazard_has_location`). | **Real latent bug** | **Fixed locally** |
| 6 | **No physical-path deduplication or "Safety comparison unavailable" banner:** `routes_v2.py` always returned 4 route objects even when 3 shared the exact same `85`-edge sequence; `App.jsx` rendered 4 separate cards and stacked duplicate map polylines. | **Real API/UX defect** | **Fixed locally** |

---

## 2. Complete End-to-End Evidence Data Path Audit

1. **Snapshot loading (`backend/app/data/loader.py`):**
   - `osm_csn_drive.json.gz`: `9,634` nodes, `25,185` edges, `evidence_keys=25,185` (every value is `{}`).
   - `osm_csn_walk.json.gz`: `7,028` nodes, `19,470` edges, `evidence_keys=19,470` (every value is `{}`).
   - Non-null tags after `loader.py`: `highway` (`25,185`), `access` (`25,185`), `oneway` (`25,185`). **`lit`, `surface`, `smoothness` are `null` on 100% of edges.**
   - Note: `osm_csn_drive.json.gz` (generated `2026-12-21T17:30:32Z`) only stored 3 keys under `osm_tags` (`lit`, `surface`, `smoothness`), before `scripts/prepare_graph.py` was expanded to 12 tags; `loader.py` safely fills the other 9 as `None` (never fabricated safe values).
2. **Production PostgreSQL database (read-only count check):**
   - `snapshots`: `2`
   - `sources`: `7`
   - `hazard_reports`: `0`
   - `moderation_events`: `0`
   - `hazard_reports_v2`: `0` (migration `004` is active in production)
   - `hazard_confirmations`: `0`
   - `hazard_audit_log`: `0`
   - `road_segment_evidence`: **`TABLE_ABSENT`** (migration `003` not applied yet)
3. **Edge-ID mapping:**
   - Snapshot edges use sequential IDs `OSM-00001`..`OSM-25185`.
   - There are currently zero DB evidence/hazard rows to mismatch; however, any future coordinate-only hazard (`edge_id=None`) would have been dropped by `build_hazard_evidence_overlay()` before our `snap_coordinate_to_edge_id()` fix.
4. **Live weather (`backend/app/services/weather_service.py`, `backend/app/routers/routes_v2.py`):**
   - Open-Meteo is integrated in `POST /api/v2/routes/plan` (unless `scenario="limited_evidence"`, `ENABLE_LIVE_WEATHER=false`, or Open-Meteo fails/times out at `4.0 s`).
   - Because production returned `source_ids: []` and `weather` missing even though `snapshot.evidence_by_edge` contained all `25,185` keys, production either hit `weather_snapshot.status == "unavailable"` (Open-Meteo outage/timeout or `ENABLE_LIVE_WEATHER=false`) or ran with `scenario="limited_evidence"`. Previously, `routes_v2.py` emitted **no** `weather_status` field or warning in either case.
   - Regional weather alone covers only `20%` factor weight and is identical on every edge, so it cannot distinguish route alternatives or make `evidence_status` sufficient.
5. **Source confidence, freshness & trust thresholds (`backend/app/risk/evidence_engine.py`, `backend/app/services/hazard_trust.py`):**
   - No thresholds excluded existing data because **zero** real road-segment observations existed.
   - Verified with deterministic fixtures that non-empty `official_verified`, `moderator_verified_audit`, `osm_tag`, and `regional_weather` observations produce `sufficient` status (`confidence >= 60`) and distinct lower-risk routes.
6. **Routing optimization (`backend/app/routing/risk_router.py`):**
   - Under uniform `r_e = 0.50` and `u_e = 1.00`, `cost_e = t_e * (1 + alpha*r_e + beta*u_e) = const * t_e`. Minimizing a positive scalar multiple of travel time **mathematically returns the exact same optimal path** as Fastest (`85` edges, `13.79 min`, `6.291 km`, `6.90 risk-min`).
   - Shortest Distance minimizes `length_m`, producing a different `106`-edge path (`15.01 min`, `6.198 km`, `7.51 risk-min`).
   - `6.90 < 7.51 risk-min` is strictly a **travel-time difference under uniform neutral prior `0.50`**, NOT evidence-backed lower danger.
7. **Frontend rendering (`frontend/src/App.jsx`, `frontend/src/components/RouteCard.jsx`, `frontend/src/components/RouteMap.jsx`):**
   - Previously rendered all 4 objects as separate cards and stacked 3 identical polylines on the map.
   - Now renders deduplicated physical alternatives with combined labels and an explicit **"Safety comparison unavailable"** banner when confidence is insufficient.

---

## 3. Local Reproduction of Production OD Pair

Using `data/pilot/osm_csn_drive.json.gz` locally (`Campus Gate (Dr. BAMU)` → `CIDCO Bus Stand / Cannaught`):

- **Snapped nodes:** origin `2633236553` (`443.8 m`), destination `3233858822` (`86.8 m`).
- **With `evidence_map={}` (matching production):**
  - `fastest`, `balanced`, `lower_estimated_risk`: identical **`85`-edge** path (`13.79 min`, `6.291 km`, `6.90 risk-min`, `score=50.0`, `conf=0.0`, `unknown_distance_share=1.0`, `source_ids=()`).
  - `shortest_distance`: distinct **`106`-edge** path (`15.01 min`, `6.198 km`, `7.51 risk-min`, `score=50.0`, `conf=0.0`, `unknown_distance_share=1.0`, `source_ids=()`).
  - `recommended_alternative`: `None` (`2` distinct physical paths out of `4` candidates).
- **With live regional weather overlaid (before confidence cap fix):**
  - `confidence` jumped misleadingly to **`60.8/100`** (`coverage=0.2, freshness=1.0, source_reliability=0.7, agreement=0.75`) despite `evidence_status="insufficient_evidence"` and `unknown_distance_share=1.0`.
- **After local confidence cap fix:**
  - `coverage=0.2` remains `insufficient_evidence` with `confidence` capped strictly below `40.0` (`39.9`), keeping raw component bars (`coverage`, `freshness`, `reliability`, `agreement`) completely truthful.

---

## 4. Safe Provenance-Tracked Real Evidence Integration Design (Task C)

To move beyond `0/100` honestly **without fabricating safety data**:

1. **Apply migration `003_road_segment_evidence.sql`** (idempotent, already reviewed) in Supabase so verified observations persist in PostgreSQL with FKs to `snapshots`, `sources`, and `user_profiles`.
2. **Stable edge matching:** Replace sequential `OSM-00001` IDs (which shift whenever OSMnx re-downloads a bbox) with deterministic `(osm_way_id, u_osmid, v_osmid, key)` or geohashed segment keys in `scripts/prepare_graph.py`; retain point-to-segment snapping (`snap_coordinate_to_edge_id`, max `100 m`) with recorded `spatial_match_m` for coordinate-only imports and user pin reports.
3. **Strict schema & provenance validation on ingest:** Require `factor` enum, `normalized_value ∈ [0, 1]`, `evidence_type` (`official_verified`, `moderator_verified_audit`, `osm_tag`, `regional_weather`, `community_unverified`), non-empty `source_id` registered in `public.sources` (license + URL + `reliability`), `observed_at` UTC timestamp, optional `expires_at`, and `is_synthetic=false`. Reject demographic proxy columns (matching `scripts/train_calibrated_model.py` ethics gate).
4. **Deduplication & conflict handling:** Deduplicate repeated records per `(snapshot_id, edge_id, factor, source_id)` within freshness windows; never overwrite disagreeing independent sources — keep all active observations so `evidence_engine.py` reduces `agreement` and surfaces `conflicting_factors`.
5. **Freshness & verification gating:** Apply factor-specific half-lives (`weather` 2 h, `flooding` 6 h, `obstruction` 12 h, `road_surface` 30 d, `lighting` 180 d, `accident_history` 365 d); revert expired records to neutral prior `0.50`. Never allow unverified community reports (outside urgent provisional warnings) to alter route scores without moderation.
6. **Practical real-data sources for Chhatrapati Sambhajinagar:**
   - Re-run `scripts/prepare_graph.py` after updating OpenStreetMap tags locally (via StreetComplete / campus audits).
   - Structured campus/corridor lighting & pothole field audits submitted via authenticated moderation queue (`campus_audit`).
   - Lawful geocoded MoRTH / `data.gov.in` / local police blackspot datasets via `scripts/ingest_incidents.py` (license reviewed, exposure-normalized when traffic counts exist).

---

## 5. Files Modified (Local Only)

- `backend/app/risk/evidence_engine.py` — cap `evidence_confidence_score` below `insufficient_confidence_max` (`39.9`) when `evidence_status == "insufficient_evidence"` and `coverage < insufficient_coverage_max`.
- `backend/app/services/compare_service.py` — consistent weather overlay across all `snapshot.edge_lookup.keys()`.
- `backend/app/services/hazard_trust.py` — `EdgeMatchResult`, `match_coordinate_to_edge()` (strict `max_distance_m=100.0`, `ambiguity_margin_m=15.0`, vertical `bridge`/`tunnel`/`layer` conflict detection within `25.0 m`, opposing one-way carriageway detection, and travel-mode access filtering — refuses auto-assignment when ambiguous), `snap_coordinate_to_edge_id()`, and optional `graph`/`mode` parameters on `build_hazard_evidence_overlay()`.
- `backend/app/routers/routes_v2.py` — `_apply_weather_overlay()` (covers all `edge_lookup` keys and preserves fresher/higher-quality edge-level weather over stale regional cache), `_deduplicate_routes()` (does not alter distance, time, geometry, or risk calculations), `weather_status`, `distinct_routes`, `route_dedup_summary`, `safety_comparison_available`, honest warnings, and `graph=snapshot.graph, mode=payload.mode` hazard snapping.
- `frontend/src/App.jsx` — render `displayRoutes` (deduplicated physical paths with client-side fallback), **"Safety comparison unavailable"** banner, deduplication summary note, and deduplicated map polylines.
- `frontend/src/components/RouteCard.jsx` — neutral-prior label when `insufficient_evidence`, `(time × prior)` clarity on `risk-min`, and combined-objectives note.
- `backend/tests/test_evidence_pipeline_dedup.py` — 11 new regression tests (including parallel roads, flyovers, opposing one-way edges, mode filtering, stale vs fresher weather, and deduplication invariance).
- `docs/qa/ROUTE_EVIDENCE_DIAGNOSTIC.md` & `docs/qa/ROUTE_DEDUPLICATION_TEST_REPORT.md` — QA reports.

---

## 6. Unresolved Limitations

- Real OSM pilot graphs for Chhatrapati Sambhajinagar genuinely have **0%** `lit`/`surface`/`smoothness` tag coverage and **0** real incident/audit records. Until lawful real observations are collected and loaded, `recommended_alternative` will remain `None` and the UI will honestly show **"Safety comparison unavailable"**.
- Sequential `OSM-XXXXX` edge IDs should be migrated to stable OSM node/way keys before joining long-lived historical crash datasets across graph rebuilds.
- Regional Open-Meteo weather alone cannot differentiate parallel corridors inside the same city.
- Remote Render outbound connectivity to Open-Meteo should be checked in Render logs once deployed (`weather_status` in `/api/v2/routes/plan` will now report it explicitly).
- No automated browser E2E/component test suite (Playwright/Cypress/Vitest) is installed in `frontend/package.json`.
- Committed locally only (`fix(v2): improve evidence handling and route deduplication`); not pushed to GitHub or deployed to Render/Vercel; migration `003` not executed.
