# Dataset Card — SafeRoute AI v2.0

**Pilot Area:** Chhatrapati Sambhajinagar (Aurangabad), Maharashtra, India  
**Updated:** 2026-12-22

> **Data Integrity Notice:** SafeRoute AI never fills missing road attributes with fabricated values. Unobserved factors remain explicitly `None` / missing and receive a neutral heuristic prior (`0.50`, uncertainty `1.0`).

---

## 1. Datasets Currently Present on Disk

| Dataset File | Type | Scale | Real vs. Synthetic | License / Attribution | Known Coverage & Limitations |
|---|---|---|---|---|---|
| `data/runtime/osm_csn_drive.json` | Real OSM Drive Graph | 9,634 nodes, 25,185 directed edges | **Real** (`is_synthetic: false`) | © OpenStreetMap contributors (ODbL) | All 12 OSM tags preserved when present in source. Currently **`0%` `lit`** and **`0%` `surface`** coverage in pilot export; `0` facilities loaded. |
| `data/runtime/osm_csn_walk.json` | Real OSM Walk Graph | 7,028 nodes, 19,470 directed edges | **Real** (`is_synthetic: false`) | © OpenStreetMap contributors (ODbL) | Pedestrian connectivity graph. Currently **`0%` `lit`** and **`0%` `surface`** coverage; `0` facilities loaded. |
| `data/fixtures/demo_graph_snapshot.json` | Demo Graph Fixture | 20 nodes, 73 edges | **Synthetic** (`is_synthetic: true`) | MIT (project fixture) | Illustrative risk proxies (`lit: 73`, `surf: 73`, demo facilities). **Must NEVER be presented as real crash/lighting data.** |
| Open-Meteo API (`/v1/forecast`) | Live Hourly Weather Forecast | 48 hourly slots per `0.02°` grid cell | **Live External** (`is_fixture: false`) | Open-Meteo Terms (free non-commercial / attribution) | City-scale coarse hourly resolution; rainfall does **NOT** confirm actual road flooding. |
| `data/runtime/osm_facilities.json` | OSM Hospitals & Police | **Missing** | N/A | ODbL (when fetched) | Upstream Overpass API returned `502`/timeouts during fetch. Offline alternative available via `scripts/extract_from_pbf.py`. |

## 2. Software Dependencies & Licenses
- **Backend:** FastAPI, Pydantic, NetworkX, httpx, psycopg, PyJWT, python-dotenv, uvicorn (MIT / BSD / Apache-2.0 compatible).
- **Frontend:** React, Vite, Leaflet, react-i18next, lucide-react, `@supabase/supabase-js` (MIT / BSD-2-Clause compatible).
- **Repository License:** MIT ([LICENSE](LICENSE)).
- **OSM Map Tiles:** `https://tile.openstreetmap.org/{z}/{x}/{y}.png` — attributed in-app per OSM Tile Usage Policy. For high-traffic production launches, switch `VITE_TILE_URL` to a paid/self-hosted tile provider.

## 3. Data Gaps & Bias Risks
- **Missing lighting/surface tags:** Real OSM exports for Chhatrapati Sambhajinagar lack widespread `lit`, `surface`, and `smoothness` annotations. The engine honestly surfaces `insufficient_evidence` / high `unknown_distance_share` instead of inventing scores.
- **No licensed official crash blackspot dataset yet:** No MoRTH / local police geocoded crash records are currently loaded.
- **No municipal authority integration:** Community hazard reports are crowdsourced and moderator-reviewed only.
- **Zero demographic proxies:** No crime, neighborhood socioeconomic, or demographic variables are used anywhere in scoring or routing.

## 4. Recommended Next Data Acquisitions (Lawful / Licensed)
1. Official licensed geocoded crash/blackspot datasets (MoRTH / `data.gov.in` / local authorities where legally permitted).
2. Volunteer/campus corridor field audits (Dr. BAMU, Jalna Rd, CIDCO, Railway Station) submitted via the Phase 4 verified hazard workflow.
3. Offline Geofabrik Maharashtra `.osm.pbf` extraction via `scripts/extract_from_pbf.py` to populate hospitals/police without relying on flaky Overpass mirrors.
