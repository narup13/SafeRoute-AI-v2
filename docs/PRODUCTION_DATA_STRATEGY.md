# Production Data Strategy — SafeRoute AI v2.0

**Pilot Area:** Chhatrapati Sambhajinagar (Aurangabad), Maharashtra, India  
**Updated:** 2026-12-23  
**Cost:** **₹0 / $0** (100% free open data + Git-tracked compressed bundle)

---

## 1. Tracked Compressed Pilot Bundle (`data/pilot/`)
Instead of requiring paid object storage or committing 19 MB of raw JSON, the real OpenStreetMap Chhatrapati Sambhajinagar pilot graphs and Nominatim emergency facilities are gzip-compressed (`compresslevel=9`) and loaded natively by `backend/app/data/loader.py` (`_read_json_file` using Python stdlib `gzip.open`).

| Artifact | Raw Size | Gzipped Size | Compression Ratio | Contents | Real vs. Synthetic |
|---|---:|---:|---:|---|---|
| `data/pilot/osm_csn_drive.json.gz` | 10.76 MB | **0.84 MB** | 7.8% | 9,634 nodes, 25,185 directed edges (12 OSM tags preserved) | **Real** (`is_synthetic: false`) |
| `data/pilot/osm_csn_walk.json.gz` | 8.31 MB | **0.67 MB** | 8.1% | 7,028 nodes, 19,470 directed edges (pedestrian graph) | **Real** (`is_synthetic: false`) |
| `data/pilot/osm_facilities.json.gz` | 0.01 MB | **< 0.01 MB** | 13.4% | 18 real hospitals + 2 real police stations (Nominatim) | **Real** (`is_synthetic: false`, availability unverified) |
| **Total bundle** | **19.08 MB** | **1.51 MB** | **7.9%** | Full pilot road network + facilities | **100% Real OSM** |

## 2. True Process Memory (OS Working Set / RSS)
Measured on Python `3.15.3` using OS `WorkingSet64` / `PeakWorkingSet64` (not just `tracemalloc`):

| Stage | Current RSS | Peak RSS | Headroom on Render Free (`512 MB`) |
|---|---:|---:|---:|
| Base Python process | 35.1 MB | 35.1 MB | ~477 MB |
| Drive graph + `PreparedGraph` + 20 facilities | 138.0 MB | 139.1 MB | ~373 MB |
| **Drive + Walk graphs + both `PreparedGraph`s** | **210.3 MB** | **210.3 MB** | **~301 MB headroom** |

## 3. Data Provenance, Attribution & Licensing
- **Road networks:** © OpenStreetMap contributors, licensed under **ODbL 1.0** (`https://www.openstreetmap.org/copyright`).
- **Emergency facilities:** OpenStreetMap Nominatim query (`2026-12-22`), **ODbL 1.0** (Overpass mirrors returned `502` timeout; Nominatim fallback added to `scripts/fetch_facilities_osm.py`).
- **Weather forecasts:** Open-Meteo API (`hourly`, 48 slots, `0.1°` cell cache, `flood_inferred = false`).
- **Map tiles:** `tile.openstreetmap.org` (attributed in-app per OSM Tile Usage Policy).

## 4. Real-Data Mode vs. Demo Mode
- **`render.yaml`:** configured for **`DATA_MODE=observed`** pointing directly to `../data/pilot/osm_csn_drive.json.gz`, `osm_csn_walk.json.gz`, and `osm_facilities.json.gz`.
- **No fabricated risk scores:** Because Chhatrapati Sambhajinagar OSM edges currently have `0%` `lit`/`surface` tags, the engine honestly displays `insufficient_evidence` / `unknown_distance_share: 1.0` instead of substituting demo values.
- **Synthetic demo fixture (`data/fixtures/demo_graph_snapshot.json`):** retained solely for local unit tests and explicit demo previews (`is_synthetic: true`, `DATA_MODE=demo`).
