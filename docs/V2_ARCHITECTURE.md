# SafeRoute AI v2.0 — Backward-Compatible Architecture (`V2_ARCHITECTURE.md`)

**Objective:** Evolve SafeRoute AI from a single-alternative, static-evidence decision-support baseline (v1.0) into an **evidence-aware predictive mobility risk intelligence system for data-scarce Indian roads (v2.0)** — while preserving **100% of v1.0 `/api/v1` endpoints, UI flows, and Supabase Auth/RLS guarantees**.

---

## 1. Guiding Architectural Principles
1. **Backward compatibility:** Every v1.0 `/api/v1/*` endpoint remains operational with unchanged required fields. New v2.0 capabilities ship under `/api/v2/*` or as **optional additive fields** on v1.0 responses.
2. **Honesty under scarcity:** Never fabricate risk scores for unobserved segments. Separate **observed evidence**, **structural priors** (clearly labeled as inferred from road class/geometry), **predicted hazard**, and **missingness uncertainty** (`epistemic` vs `aleatoric`).
3. **Graceful degradation:** Every external feed or ML layer falls back deterministically to the transparent v1.0 CARRE baseline (`0.35 / 0.25 / 0.20 / 0.20`, prior `0.5`).
4. **Zero demographic proxies:** Only road, environment, temporal, and licensed incident/audit features enter scoring or predictive models.

---

## 2. High-Level v2.0 Logical Architecture

```mermaid
flowchart TD
    subgraph Ingestion["Offline & Scheduled Evidence Pipeline"]
        PBF["Geofabrik OSM .osm.pbf\n(drive + walk + POIs)"]
        INC["Lawful Incident CSVs\n(MoRTH / iRAD MOU / blackspots)"]
        AUD["Verified Field Audits\n& Community Reports (RLS/RBAC)"]
        WX["Live Open-Meteo Weather\n+ Rain/Flood Triggers"]
    end

    subgraph Store["Versioned Data & Spatial Layer"]
        PG["Supabase PostgreSQL + PostGIS\n(users, profiles, audits, evidence_obs,\nevidence_decay, snapshots)"]
        SNAP["Immutable Versioned Snapshots\n(graph + edge features + coverage index)"]
    end

    subgraph Engine["v2.0 Mobility Risk Intelligence Engine"]
        FEAT["Edge Feature Store\n(lit, surface, highway, junction density,\nwidth, curvature, underpass flag)"]
        DECAY["Freshness & Reliability Decay\n(source trust x exp(-age / tau))"]
        CALIB["Predictive Hazard Layer (Optional)\n(Calibrated Model + Conformal Bounds;\nCARRE Fallback)"]
        PARETO["Exact Multi-Objective Routing\n(Label-Setting CSP / Pareto Frontier:\nTime, Exposure, Uncertainty)"]
    end

    subgraph API["FastAPI Modular Monolith"]
        V1["/api/v1/* (Preserved v1.0 Contract)"]
        V2["/api/v2/* (Pareto, Coverage Map,\nTime-Window Forecast, Audit Tasks)"]
        AUTH["JWKS-First Auth (ES256/RS256)\n+ DB-Authoritative RBAC"]
    end

    subgraph UI["React + Leaflet PWA"]
        PLAN["Multi-Route Pareto Comparison\n+ Time-Slider Risk Preview"]
        COV["Evidence Coverage Overlay\n(Observed vs Prior vs Missing)"]
        TASK["Targeted Field-Audit Mode\n(High-Value-of-Information Roads)"]
    end

    PBF --> SNAP
    INC --> PG
    AUD --> PG
    PG --> SNAP
    SNAP --> FEAT
    WX --> DECAY
    FEAT --> DECAY
    DECAY --> CALIB
    CALIB --> PARETO
    PARETO --> V1
    PARETO --> V2
    AUTH --> V1
    AUTH --> V2
    V1 --> UI
    V2 --> UI
```

---

## 3. Key v2.0 Subsystem Upgrades

### 3.1 Preserving Rich OSM Edge Attributes (`loader.py`)
- Extend `LoadedSnapshot` to retain `highway`, `oneway`, `maxspeed_kmh`, `osm_tags`, `junction_degree`, `is_underpass_proxy` (bridge/tunnel tags), and `bearing_change` (sharp curve proxy) — enabling **honest structural priors** distinct from verified hazard observations.

### 3.2 Hierarchical Evidence & Freshness Decay (`backend/app/risk/evidence_v2.py`)
- Replace binary valid/expired flags with continuous **time-decay quality**:
  $$q_{e,i}(t) = \text{reliability}_{\text{source}} \cdot \text{match\_quality}_{\text{spatial}} \cdot \exp\!\left(-\frac{\max(0, \Delta t)}{\tau_i}\right)$$
  with factor-specific half-lives $\tau_i$ (e.g., flooding 6 h, obstruction 12 h, weather 2 h, pothole 30 d, lighting 180 d, historical crashes 365 d).
- **Corroboration weighting:** Multiple independent verified audit/community reports increase $q$ asymptotically (never exceeding `0.90` without official audit).
- **Explicit evidence provenance per edge:** `observed_direct`, `observed_regional`, `corridor_prior`, or `unobserved`.

### 3.3 Exact Multi-Objective / Pareto Routing (`backend/app/routing/pareto.py`)
- Keep v1.0 `_bidirectional_astar` for `/api/v1/routes/compare`.
- Add a **bounded label-setting Constrained Shortest Path (CSP) / Pareto router** for `/api/v2/routes/compare` returning up to **4 distinct profiles** within the user's detour cap:
  1. `fastest` (minimum travel time)
  2. `balanced` (minimum scalarized risk-time trade-off)
  3. `lowest_exposure` (minimum modeled risk-minutes within cap)
  4. `highest_confidence` (maximizes observed evidence coverage within cap — prevents hiding blind spots!)
- Add **turn-type & junction-density penalties** (right turns / uncontrolled arterial merges weighted higher for `two_wheeler` and `walk`).

### 3.4 Predictive Risk & Uncertainty Quantification (`backend/app/risk/predictor.py`)
- **Two-tier design (honest fallback):**
  - *Tier 1 (Default — always available):* Transparent CARRE v2 with continuous decay + structural priors labeled clearly as rule-based estimates.
  - *Tier 2 (Activated only after validation gate passes):* Spatial/temporal holdout-validated regularized model (Logistic Regression / Gradient Boosted Trees if justified by sample size) producing **relative hazard score + calibrated uncertainty interval (e.g., conformal / bootstrap bounds)** and SHAP-like additive factor contributions.
- **No black-box magic:** Every prediction surfaces its **model version, training data date, feature missingness, and baseline comparison status**.

### 3.5 Value-of-Information (VoI) Audit Targeting
- Computes an **Audit Priority Score** per road segment combining traffic/centrality (betweenness or road class), missingness ($1 - c_e$), and proximity to key hubs (Dr. BAMU, Jalna Rd, CIDCO, Railway Station).
- Exposes `GET /api/v2/audit/targets` so student/campus volunteers immediately see the **highest-impact un-audited roads** to survey first — directly solving India's data-scarcity cold-start problem!

### 3.6 Backward-Compatible API Surface (`/api/v2`)
| Endpoint | Purpose | Auth |
| --- | --- | --- |
| `POST /api/v2/routes/compare` | Returns Pareto route set (`fastest`, `balanced`, `lowest_exposure`, `highest_confidence`), interval bounds, temporal risk profile, and edge-level evidence overlay. | Guest |
| `GET /api/v2/coverage` | Bounded GeoJSON road-segment coverage & confidence map (`observed` vs `partial` vs `unobserved`). | Guest |
| `GET /api/v2/audit/targets` | Top un-audited high-impact road segments for targeted Campus Field Audits. | Guest / User |
| `GET /api/v2/weather/forecast` | Next 12-hour Open-Meteo rainfall/visibility window for departure-time risk comparison. | Guest |
| `POST /api/v2/audits` | Structured batch/corridor field audit submission (lighting + surface + flooding risk + optional photo ref). | Optional (attribution if signed in) |
| `GET /api/v2/admin/metrics` | Coverage %, moderation turnaround, snapshot history, model validation status. | `moderator` / `admin` |

### 3.7 Auth, Security & Environment Architecture
- Load `.env` reliably in `config.py` (using `python-dotenv` with `override=False`, never overriding container env vars).
- Keep **Supabase JWKS (`ES256` / `RS256`)** as sole production authentication; require explicit `ENABLE_BREAK_GLASS_KEY=true` opt-in for `MODERATOR_API_KEY` (disabled by default in production).
- Separate `002_users_and_roles.sql` Supabase-only RLS/triggers from optional generic Postgres schema if ever deploying to Neon.
- Store published versioned snapshots in **object storage (Cloudflare R2 / Supabase Storage)** with SHA-256 manifest verification so Render restarts never lose published updates.
- Add **Cloudflare Turnstile** widget on `ReportForm` paired with server verification.
