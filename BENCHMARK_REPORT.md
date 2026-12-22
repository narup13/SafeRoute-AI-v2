# Benchmark Report — SafeRoute AI v2.0

**Execution Date:** 2026-12-22  
**Branch / Commit:** `feature/v2-evidence-aware-routing` (`6d3d87e`)  
**OD Pair:** Campus Gate (Dr. BAMU) `(19.9016, 75.3118)` → CIDCO Bus Stand `(19.8775, 75.3575)`

> **Important:** Real-world OSM graphs currently lack `lit`/`surface`/incident datasets, so modeled exposure differences appear only on the synthetic demo fixture (illustrative only — **NOT** real-world crash-reduction claims).

---

## 1. Runtime Latency (No Profiling Overhead)
| Graph | Nodes | Directed Edges | Algorithm (All 4 Objectives) | Warm Latency |
|---|---:|---:|---|---:|
| `osm_csn_drive.json` *(real OSM)* | 9,634 | 25,185 | Bidirectional A\* (`shortest`, `fastest`, `balanced`, `lower_risk`) | **743.3 ms** |
| `osm_csn_drive.json` *(real OSM)* | 9,634 | 25,185 | Dijkstra (`use_dijkstra=True`) | **262.1 ms** |
| `osm_csn_walk.json` *(real OSM)* | 7,028 | 19,470 | Bidirectional A\* (`walk` profile) | **542.4 ms** |
| Emergency Accessibility *(drive)* | 9,634 | 25,185 | Multi-source Dijkstra (`no_facilities_mapped`) | **0.1 ms** |

### Memory Footprint (`tracemalloc`, Drive + Walk Loaded Simultaneously)
- **Current traced memory:** **`158.1 MB`**
- **Peak traced memory:** **`189.3 MB`**
- Fits within Render's `512 MB` free-tier container limit.

*(Note: With `tracemalloc` instrumentation active, Python object tracking slowed routing loops sharply — `22,201.6 ms` drive A\* / `9,410.9 ms` drive Dijkstra / `8,335.0 ms` walk A\* — confirming the uninstrumented timings above represent true user-facing latency.)*

## 2. Comparison Against Routing Baselines
### A. Real OSM Drive Graph (`osm_csn_drive.json` — `0%` `lit`/`surface` tags)
| Route Objective | Travel Time | Distance | Evidence Confidence | Unknown Dist. Share | Recommended |
|---|---:|---:|---:|---:|---|
| `shortest_distance` | 15.01 min | 6.198 km | 0.0 / 100 | 100% | Baseline |
| `fastest` | 13.79 min | 6.291 km | 0.0 / 100 | 100% | Baseline |
| `balanced` | 13.79 min | 6.291 km | 0.0 / 100 | 100% | Suppressed (`insufficient_evidence`) |
| `lower_estimated_risk` | 13.79 min | 6.291 km | 0.0 / 100 | 100% | **`None`** (honest suppression) |

### B. Real OSM Walk Graph (`osm_csn_walk.json`)
- `fastest`: `85.88 min`, `6.851 km`, `recommended_alternative = None` (honest suppression).

### C. Synthetic Demo Fixture (`demo_graph_snapshot.json` — 20 nodes, 73 edges — ILLUSTRATIVE ONLY)
| Route Objective | Travel Time | Modeled Exposure | Delta vs. Fastest |
|---|---:|---:|---|
| `fastest` | 13.71 min | 7.70 risk-min | Baseline |
| `lower_estimated_risk` | 13.89 min | 3.21 risk-min | `+0.18 min` (`+1.3%`), **`-4.49 risk-min` (`-58.3%` modeled heuristic proxy)** |

> **Do NOT cite `-58.3%` as a real-world safety outcome.** It demonstrates only that the router optimizes the configured heuristic cost function on the synthetic demo graph.

## 3. Performance Optimization Notes
- `use_dijkstra=True` ran faster (`262.1 ms`) than `bidirectional_astar_admissible` (`743.3 ms`) on the unlit 25k-edge graph because the A\* heuristic uses a conservative `120 km/h` speed bound (weak pruning in urban streets) while adding heap/reverse-search overhead. Precomputing per-edge evidence assessments at snapshot load time and tightening admissible bounds are straightforward future optimizations.
