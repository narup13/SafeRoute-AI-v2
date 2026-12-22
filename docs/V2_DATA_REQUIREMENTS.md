# SafeRoute AI v2.0 — Data Requirements & Scarcity Strategy (`V2_DATA_REQUIREMENTS.md`)

**Core Reality:** Indian tier-2 cities (including **Chhatrapati Sambhajinagar**) lack complete, open, real-time segment-level safety feeds. SafeRoute AI v2.0 must explicitly distinguish **verified real observations** from **missingness** and **regional/structural priors** — never inventing data.

---

## 1. Current Data Baseline (Verified on Disk, 22 Dec 2026)
| Artifact | Nodes / Edges | `lit` Obs | `surface` Obs | Incidents | Synthetic? |
| --- | --- | --- | --- | --- | --- |
| `data/fixtures/demo_graph_snapshot.json` | `20 / 73` | `73 (100%)` | `73 (100%)` | `73 (100%)` | **Yes (demo only)** |
| `data/runtime/osm_csn_drive.json` | `9,634 / 25,185` | `0 (0.0%)` | `0 (0.0%)` | `0 (0.0%)` | No (real OSM geometry) |
| `data/runtime/osm_csn_walk.json` | `7,028 / 19,470` | `0 (0.0%)` | `0 (0.0%)` | `0 (0.0%)` | No (real OSM geometry) |
| `data/runtime/osm_facilities.json` | Missing | — | — | — | Not fetched yet |

---

## 2. Target v2.0 Data Inventory & Licensing

| Layer | Preferred Real Source | Update Cadence | Access / Cost | License / Legal Check | Minimum Acceptable Quality |
| --- | --- | --- | --- | --- | --- |
| **Road Graph (`drive` + `walk`)** | Geofabrik India `.osm.pbf` (`extract_from_pbf.py`) | Monthly | Free | ODbL 1.0 (attribution required) | Valid topology, `oneway`, `highway`, `bridge`/`tunnel`, `maxspeed` |
| **Emergency POIs** | Geofabrik `.osm.pbf` POIs (fallback: ABDM / Maharashtra Police directory) | Monthly | Free | ODbL 1.0 | Lat/lon + category + `observed_at` (availability stays `unverified`) |
| **Weather & Forecast** | Open-Meteo current + 12 h forecast (optional IMD alert cross-check) | Hourly | Free non-commercial tier | CC BY 4.0 | Regional grid quality capped `<= 0.78`; TTL `<= 90 min` |
| **Road Surface & Potholes** | Structured Campus/Volunteer Field Audits + OSM `surface`/`smoothness` + civic portal | Continuous (30 d half-life) | Free (community) | Contributor terms (no PII) | Geo-tagged edge/pin, timestamped, moderator-approved |
| **Night Lighting** | Targeted evening Campus Field Audits (19:00–22:00 IST) + OSM `lit` | Quarterly (180 d half-life) | Free (community) | Contributor terms (no PII) | Explicitly tagged `well_lit` / `dim` / `unlit` / `not_observed` |
| **Localized Flooding / Closures** | Verified community reports + low-elevation/underpass OSM flags | Event-driven (6–12 h TTL) | Free | Contributor terms | Corroborated or moderator-verified before routing impact |
| **Historical Crash / Blackspots** | Official geocoded extract (**iRAD / eDAR** MOU, State Police / PWD blackspot lists) | Annual / Quarterly | Institutional MOU / RTI | Dataset-specific (verify redistribution!) | Geocoded lat/lon, date, severity; flag unnormalized exposure bias |
| **Traffic Exposure (Optional)** | Road-class proxy or municipal AADT counts (when licensed) | Annual | Official / survey | Verify license | Used to normalize crash rates; never invent exact vehicle counts |

**Strictly Prohibited Data Sources:**
- Scraped Google Maps / Waze traffic or incident data (violates ToS).
- Demographic, income, religion, caste, gender, or crime-stigma neighborhood proxies.
- Unconsented personal tracking or PII inside hazard notes.

---

## 3. Data Schema Requirements for v2.0

### 3.1 Structured Field Audit Observation (`evidence_observations`)
Each verified observation requires:
- `observation_id` (UUID), `edge_id`, `factor` (`road_surface` | `lighting` | `flooding` | `obstruction` | `accident_history`)
- `raw_label` (e.g., `unlit`, `potholes`), `normalized_value` (`[0, 1]`)
- `evidence_tier` (`official_verified` | `moderator_verified_audit` | `osm_tag` | `regional_weather` | `structural_prior`)
- `source_id`, `observed_at`, `expires_at`, `decay_half_life_hours`
- `spatial_match_m` (snap distance from GPS/pin to edge)
- `corroboration_count` (independent approved observations)
- `submitted_by` (nullable UUID), `reviewed_by` (moderator/admin UUID), `exposure_bias_flag` (boolean)

### 3.2 Structural Priors (Strictly Separated from Observed Evidence)
- Derived deterministically from OSM geometry (e.g., `highway=trunk` intersection degree, `tunnel=yes` underpass flood susceptibility, sharp curve angle).
- Must carry **`evidence_tier = "structural_prior"`** and **low quality (`q <= 0.25`)** so structural priors *never* push a road over the `60/100` confidence threshold by themselves!

---

## 4. Minimum Data Gates Before Enabling v2.0 Features

| Feature | Minimum Data Requirement | Fallback When Unmet |
| --- | --- | --- |
| **Route Comparison (`/v2/routes/compare`)** | Real `drive` + `walk` OSM graphs + live Open-Meteo | Synthetic demo mode (`DEMO` badge clearly shown) |
| **Coverage Overlay (`/v2/coverage`)** | Any loaded graph snapshot | Renders `0%` observed honestly in slate/amber |
| **Audit Targeting (`/v2/audit/targets`)** | Real OSM graph topology + `evidence` coverage map | Ranks by `highway` class & junction degree |
| **Corridor Confidence >= 60 (Pilot)** | Direct verified audits on **>= 10 priority corridors** (~100–250 directed edges covering Dr. BAMU, Jalna Rd, CIDCO, Kranti Chowk, Railway Station) | Suppress lower-risk badge (`< 60` rule) |
| **ML Calibrated Risk Model (PRD FR-09)** | **>= 100 real, non-synthetic, geographically distributed** labeled observations with timestamps + spatial/temporal holdout Brier beating baseline | Keep transparent CARRE baseline weights |

---

## 5. Privacy, Retention & Bias Rules
- **Retention:** Temporary hazards (`flooding` 12 h, `obstruction` 24 h); infrastructure audits (`pothole`, `lighting` 30–180 d); moderation audit logs (12 months); zero raw journey OD logs.
- **Geographic Equity Audit:** Every snapshot build and ML training run must report **4-quadrant (NW / NE / SW / SE) coverage % and missingness gap**. Target missingness gap `<= 25%` before claiming city-wide coverage.
