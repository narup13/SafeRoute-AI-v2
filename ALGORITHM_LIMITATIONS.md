# Algorithm & Model Limitations — SafeRoute AI v2.0

> **Core Disclosure:** SafeRoute AI v2.0 is a **deterministic, evidence-aware heuristic decision-support system**. It does **NOT** predict validated accident probabilities, does **NOT** run a trained machine learning model in production (`is_ml_model = false`), and does **NOT** guarantee a safe journey or emergency response.

---

## 1. Evidence-Aware Risk & Confidence Engine (Phase 1)
- **Heuristic composite weights:** `coverage (0.35)`, `freshness (0.25)`, `source_reliability (0.25)`, `agreement (0.15)` are configurable defaults, not empirically optimized parameters.
- **Missing data prior:** Unobserved/expired factors receive neutral prior `0.50`. This prevents treating missing roads as "safe", but it cannot distinguish an actually low-risk unmapped road from a genuinely hazardous unmapped road.
- **Single-source corroboration cap:** Uncorroborated single observations cap agreement at `0.75`.
- **Conflict detection:** Uses population standard deviation (`>= 0.22`) across valid observations on the same factor; subtle disagreements or coordinated false reports may not be flagged automatically.

## 2. Risk-Aware Graph Routing (Phase 2)
- **Composite edge cost:** $\text{cost}_e = t_e \cdot (1 + \alpha r_e + \beta u_e)$ is strictly nonnegative and optimized via bidirectional A\* (or exact Dijkstra).
- **Single-pass profile search:** Computes one optimal route per objective (`shortest_distance`, `fastest`, `balanced`, `lower_estimated_risk`). If `lower_estimated_risk` slightly exceeds the detour cap, it is marked `eligible_within_cap = false` rather than enumerating full k-shortest / constrained shortest paths (CSP) inside the cap.
- **No live traffic:** Edge travel times derive from static road speed estimates (`maxspeed` or highway-class defaults), not live traffic congestion, signals, or turn restrictions.
- **Zero-tag sparsity on real OSM graph:** When all road edges share the neutral `0.50` prior (as on the current raw `osm_csn_drive.json`), `balanced` and `lower_estimated_risk` collapse to `fastest`, and recommendations are honestly suppressed as `insufficient_evidence`.

## 3. Personalized Mobility Risk Profiles (Phase 3)
- **Unvalidated heuristic defaults:** Car, Motorcycle, and Pedestrian weights and hazard multipliers (`1.35×` surface for motorcycles, `1.30×` night lighting for pedestrians, etc.) are documented domain heuristics (`is_calibrated = false`), not calibrated from Indian crash/injury-severity registries.
- **Fallback walk graph:** When a dedicated pedestrian graph is absent, walking routes fall back to the drive graph with a `6.2×` speed multiplier, which approximates timing roughly and may omit footpaths or pedestrian shortcuts.

## 4. Hazard Trust & Verification Lifecycle (Phase 4)
- **Sybil/collusion risk:** Requiring authenticated accounts and blocking self-confirmation mitigates casual abuse, but determined multi-account collusion requires external identity checks, rate limiting, and moderator review.
- **Provisional urgent warnings:** High-severity pending reports (`flooding`, `obstruction`) emit clearly labeled **unverified provisional warnings**; false alarms are possible until verified by a moderator or resolved.
- **No municipal integration:** Hazards are community-submitted only — never confirmed by city/police/municipal control rooms.

## 5. Arrival-Time Weather Risk Assessment (Phase 5)
- **Coarse spatial/temporal resolution:** Open-Meteo provides hourly gridded forecasts (~`0.02°` cache cell), which miss micro-scale cloudbursts, underpass waterlogging, and localized fog patches.
- **No flood inference:** Heavy rainfall increases wet-surface/visibility heuristic proxies only (`flood_inferred = false`). Actual flooding depends on drainage, elevation, and verified ground observations.
- **Lead-time uncertainty:** Forecast quality decays exponentially with lead time (`half-life = 36 h`) and fetch age (`half-life = 3 h`).

## 6. Emergency Accessibility (Phase 6)
- **Operational status unknown:** Unless explicit verified evidence is supplied, hospitals/police/assistance locations are reported with `open_status_verified = false` (`operational_status = "unverified"`).
- **No response guarantee:** Estimated road travel time ignores live congestion, ambulance availability, ER capacity, or staffing (`guaranteed_response = false`).

## 7. Calibration & Future ML Gate
- `scripts/train_calibrated_model.py` refuses to promote any model trained on synthetic data or fewer than `>= 100` real labeled observations. Until real licensed incident and corridor-audit datasets are collected and temporally/spatially validated, the transparent deterministic heuristic remains the active engine.
