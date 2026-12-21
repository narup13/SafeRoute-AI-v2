"""Build the deterministic synthetic demo snapshot for Chhatrapati Sambhajinagar.

All risk, surface, lighting, incident, and weather values generated here are SYNTHETIC
for software testing and demo UX only — never real crash or safety observations.

Usage:
    python scripts/build_demo_snapshot.py
"""

from __future__ import annotations

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_PATH = ROOT / "data" / "fixtures" / "demo_graph_snapshot.json"
MANIFEST_PATH = ROOT / "data" / "fixtures" / "manifest.json"
SOURCES_PATH = ROOT / "data" / "manifest" / "sources.json"

SNAPSHOT_CREATED = "2026-12-21T00:00:00Z"
EXPIRES_VALID = "2027-06-30T00:00:00Z"
EXPIRES_OLD = "2026-10-01T00:00:00Z"  # Used on one edge to verify expiry handling

NODES = [
    {"id": "n_bamu", "label": "Campus Gate (Dr. BAMU)", "lat": 19.9016, "lon": 75.3118},
    {"id": "n_bibi", "label": "Bibi Ka Maqbara Rd", "lat": 19.9012, "lon": 75.3208},
    {"id": "n_begumpura", "label": "Begumpura Crossing", "lat": 19.8955, "lon": 75.3142},
    {"id": "n_delhi_gate", "label": "Delhi Gate", "lat": 19.8958, "lon": 75.3282},
    {"id": "n_tv_center", "label": "TV Center / Hudco", "lat": 19.8962, "lon": 75.3478},
    {"id": "n_ghati", "label": "Ghati Hospital Junction", "lat": 19.8879, "lon": 75.3156},
    {"id": "n_library", "label": "City Library / Town Hall", "lat": 19.8878, "lon": 75.3245},
    {"id": "n_gulmandi", "label": "Paithan Gate / Gulmandi", "lat": 19.8832, "lon": 75.3292},
    {"id": "n_nirala", "label": "Nirala Bazar", "lat": 19.8805, "lon": 75.3204},
    {"id": "n_kranti", "label": "Kranti Chowk", "lat": 19.8762, "lon": 75.3282},
    {"id": "n_seven_hills", "label": "Seven Hills (Jalna Rd)", "lat": 19.8746, "lon": 75.3442},
    {"id": "n_cidco", "label": "CIDCO Bus Stand / Cannaught", "lat": 19.8775, "lon": 75.3575},
    {"id": "n_prozone", "label": "Prozone Mall / API Corner", "lat": 19.8732, "lon": 75.3672},
    {"id": "n_airport", "label": "Chikalthana Airport Corridor", "lat": 19.8660, "lon": 75.3802},
    {"id": "n_station", "label": "Railway Station", "lat": 19.8615, "lon": 75.3110},
    {"id": "n_osmanpura", "label": "Osmanpura Circle", "lat": 19.8672, "lon": 75.3258},
    {"id": "n_padegaon", "label": "Padegaon West", "lat": 19.8700, "lon": 75.3028},
    {"id": "n_sutgirni", "label": "Sutgirni Chowk / Garkheda", "lat": 19.8612, "lon": 75.3488},
    {"id": "n_beed_bypass", "label": "Beed Bypass East", "lat": 19.8520, "lon": 75.3482},
    {"id": "n_mukundwadi", "label": "Mukundwadi Junction", "lat": 19.8602, "lon": 75.3698},
]

NODE_MAP = {n["id"]: n for n in NODES}


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def make_curve(u: dict, v: dict, bend: float = 0.0) -> list[list[float]]:
    mid_lon = (u["lon"] + v["lon"]) / 2.0
    mid_lat = (u["lat"] + v["lat"]) / 2.0
    dlon = v["lon"] - u["lon"]
    dlat = v["lat"] - u["lat"]
    # Slight deterministic perpendicular curve for visual legibility on the map
    c_lon = round(mid_lon - dlat * bend, 6)
    c_lat = round(mid_lat + dlon * bend, 6)
    return [
        [round(u["lon"], 6), round(u["lat"], 6)],
        [c_lon, c_lat],
        [round(v["lon"], 6), round(v["lat"], 6)],
    ]


# Edge profiles: (acc, surf, light, weather, quality_base)
PROFILES = {
    "high_risk": (0.78, 0.72, 0.68, 0.42, 0.84),
    "moderate": (0.48, 0.44, 0.40, 0.36, 0.85),
    "lower_risk": (0.18, 0.20, 0.16, 0.28, 0.88),
    "hotspot": (0.86, 0.82, 0.74, 0.48, 0.86),
    "sparse_obs": (0.52, 0.55, 0.60, 0.38, 0.45),
}

# Road segments: (u, v, name, speed_kmh, profile, bidirectional, bend, extra_time_min, key, is_closed)
SEGMENTS = [
    # Northern Campus / Bibi Ka Maqbara loop
    ("n_bamu", "n_begumpura", "University Main Rd", 32, "hotspot", True, 0.06, 0.0, 0, False),
    ("n_bamu", "n_bibi", "Maqbara Avenue", 28, "lower_risk", True, 0.08, 0.4, 0, False),
    ("n_bibi", "n_delhi_gate", "Delhi Gate Heritage Rd", 30, "lower_risk", True, 0.05, 0.3, 0, False),
    ("n_begumpura", "n_ghati", "Ghati Link Rd", 30, "moderate", True, -0.04, 0.0, 0, False),
    ("n_begumpura", "n_library", "Bhadkal Gate Rd", 26, "high_risk", True, 0.04, 0.0, 0, False),
    ("n_delhi_gate", "n_library", "Town Hall East Rd", 28, "lower_risk", True, -0.05, 0.2, 0, False),
    ("n_delhi_gate", "n_tv_center", "Hudco Ring Connector", 38, "lower_risk", True, 0.08, 0.5, 0, False),
    # Central core (Campus -> Library -> Kranti Chowk -> Seven Hills -> CIDCO)
    ("n_ghati", "n_library", "Panchakki - Town Hall Rd", 28, "lower_risk", True, -0.06, 0.3, 0, False),
    ("n_ghati", "n_nirala", "Nirala Bazar West Rd", 28, "lower_risk", True, -0.05, 0.2, 0, False),
    ("n_library", "n_gulmandi", "Gulmandi Bazaar Rd", 24, "high_risk", True, 0.05, 0.0, 0, False),
    ("n_library", "n_nirala", "Samarth Nagar Rd", 28, "lower_risk", True, 0.05, 0.3, 0, False),
    ("n_gulmandi", "n_kranti", "Paithan Gate - Kranti Rd", 26, "hotspot", True, 0.03, 0.0, 0, False),
    ("n_nirala", "n_kranti", "Nirala - Kranti Connector", 26, "moderate", True, -0.04, 0.1, 0, False),
    # Jalna Road arterial (parallel edge example: main road vs calmer service road)
    ("n_kranti", "n_seven_hills", "Jalna Rd (Main Arterial)", 38, "hotspot", True, 0.0, 0.0, 0, False),
    ("n_kranti", "n_seven_hills", "Jalna Rd (Lit Service Lane)", 26, "lower_risk", True, -0.08, 0.8, 1, False),
    ("n_seven_hills", "n_cidco", "Jalna Rd - CIDCO", 38, "high_risk", True, 0.02, 0.0, 0, False),
    ("n_cidco", "n_prozone", "API Corner Corridor", 34, "moderate", True, 0.04, 0.0, 0, False),
    ("n_prozone", "n_airport", "Chikalthana Airport Rd", 42, "lower_risk", True, -0.03, 0.0, 0, False),
    # HUDCO / TV Center northern calmer bypass
    ("n_tv_center", "n_cidco", "TV Center - CIDCO Rd", 36, "lower_risk", True, 0.07, 0.3, 0, False),
    ("n_tv_center", "n_seven_hills", "Hudco Cross Rd", 34, "lower_risk", True, -0.06, 0.4, 0, False),
    ("n_tv_center", "n_prozone", "N-11 Outer Loop", 38, "lower_risk", True, 0.09, 0.6, 0, False),
    # One-way corridor demonstration (eastbound only)
    ("n_gulmandi", "n_seven_hills", "Roshan Gate One-Way", 30, "moderate", False, 0.07, 0.0, 0, False),
    # South / Railway Station / Osmanpura / Garkheda
    ("n_padegaon", "n_ghati", "Padegaon - Ghati Rd", 34, "moderate", True, 0.05, 0.0, 0, False),
    ("n_padegaon", "n_station", "Station West Link", 32, "high_risk", True, -0.05, 0.0, 0, False),
    ("n_nirala", "n_osmanpura", "Adalat Rd", 32, "lower_risk", True, -0.04, 0.2, 0, False),
    ("n_kranti", "n_osmanpura", "Kranti - Osmanpura Rd", 34, "high_risk", True, 0.04, 0.0, 0, False),
    ("n_station", "n_osmanpura", "Railway Station Rd", 34, "moderate", True, 0.03, 0.0, 0, False),
    ("n_station", "n_beed_bypass", "South Station Bypass", 40, "lower_risk", True, -0.06, 0.5, 0, False),
    ("n_osmanpura", "n_sutgirni", "Garkheda Main Rd", 34, "lower_risk", True, -0.04, 0.3, 0, False),
    ("n_seven_hills", "n_sutgirni", "Gajanan Maharaj Rd", 34, "moderate", True, 0.05, 0.0, 0, False),
    ("n_sutgirni", "n_beed_bypass", "Sutgirni - Beed Bypass", 42, "lower_risk", True, 0.04, 0.0, 0, False),
    ("n_sutgirni", "n_mukundwadi", "Garkheda - Mukundwadi", 36, "moderate", True, -0.05, 0.0, 0, False),
    ("n_beed_bypass", "n_mukundwadi", "Beed Bypass East", 44, "lower_risk", True, 0.06, 0.2, 0, False),
    ("n_cidco", "n_mukundwadi", "CIDCO South Link", 32, "sparse_obs", True, 0.04, 0.0, 0, False),
    ("n_prozone", "n_mukundwadi", "MIDC Link Rd", 36, "moderate", True, -0.03, 0.0, 0, False),
    ("n_mukundwadi", "n_airport", "Mukundwadi - Airport Link", 40, "lower_risk", True, 0.04, 0.0, 0, False),
    # Confirmed closure example (must always be excluded by router)
    ("n_osmanpura", "n_seven_hills", "Underpass Construction (Closed)", 30, "hotspot", True, 0.0, 0.0, 0, True),
]


def build_snapshot() -> dict:
    edges = []
    evidence = {}
    limited_evidence = {}
    edge_idx = 1

    for u_id, v_id, name, speed_kmh, profile, bidir, bend, extra_min, key, is_closed in SEGMENTS:
        u = NODE_MAP[u_id]
        v = NODE_MAP[v_id]
        dist_m = max(120.0, haversine_m(u["lat"], u["lon"], v["lat"], v["lon"]) * 1.12)
        travel_min = max(0.8, (dist_m / 1000.0) / speed_kmh * 60.0 + extra_min)
        acc, surf, light, weather, q_base = PROFILES[profile]

        directions = [(u_id, v_id, make_curve(u, v, bend))]
        if bidir:
            rev_geom = list(reversed(make_curve(u, v, -bend * 0.6)))
            directions.append((v_id, u_id, rev_geom))

        for src, dst, geom in directions:
            eid = f"S-{edge_idx:02d}"
            edge_idx += 1
            edges.append(
                {
                    "edge_id": eid,
                    "u": src,
                    "v": dst,
                    "key": key,
                    "name": name,
                    "length_m": round(dist_m, 1),
                    "travel_min": round(travel_min, 2),
                    "mode": "drive",
                    "access": ["drive"],
                    "is_closed": is_closed,
                    "geometry": geom,
                }
            )

            # Small deterministic variation per edge so routes produce crisp, readable deltas
            jitter = ((edge_idx % 5) - 2) * 0.015
            exp_ts = EXPIRES_OLD if eid == "S-12" else EXPIRES_VALID
            evidence[eid] = {
                "accident_history": {
                    "value": round(min(1.0, max(0.05, acc + jitter)), 3),
                    "quality": round(q_base, 3),
                    "is_synthetic": True,
                    "observed_at": SNAPSHOT_CREATED,
                    "expires_at": EXPIRES_VALID,
                    "source_id": "src-demo-incidents",
                },
                "road_surface": {
                    "value": round(min(1.0, max(0.05, surf - jitter)), 3),
                    "quality": round(min(0.95, q_base + 0.02), 3),
                    "is_synthetic": True,
                    "observed_at": SNAPSHOT_CREATED,
                    "expires_at": exp_ts,
                    "source_id": "src-demo-surface",
                },
                "lighting": {
                    "value": round(min(1.0, max(0.05, light + jitter)), 3),
                    "quality": round(max(0.35, q_base - 0.04), 3),
                    "is_synthetic": True,
                    "observed_at": SNAPSHOT_CREATED,
                    "expires_at": EXPIRES_VALID,
                    "source_id": "src-demo-lighting",
                },
                "weather": {
                    "value": round(min(1.0, max(0.05, weather)), 3),
                    "quality": 0.85,
                    "is_synthetic": True,
                    "observed_at": SNAPSHOT_CREATED,
                    "expires_at": EXPIRES_VALID,
                    "source_id": "src-demo-weather",
                },
            }

            # Limited-evidence scenario: withhold lighting and incident observations so confidence < 60
            limited_evidence[eid] = {
                "road_surface": {
                    "value": round(min(1.0, max(0.05, surf)), 3),
                    "quality": 0.82,
                    "is_synthetic": True,
                    "observed_at": SNAPSHOT_CREATED,
                    "expires_at": EXPIRES_VALID,
                    "source_id": "src-demo-surface",
                },
                "weather": {
                    "value": round(min(1.0, max(0.05, weather)), 3),
                    "quality": 0.78,
                    "is_synthetic": True,
                    "observed_at": SNAPSHOT_CREATED,
                    "expires_at": EXPIRES_VALID,
                    "source_id": "src-demo-weather",
                },
            }

    sources = [
        {
            "id": "src-demo-graph",
            "provider": "SafeRoute AI Synthetic Pilot Graph (Chhatrapati Sambhajinagar coords)",
            "license": "Project fixture (MIT); replace with OpenStreetMap (ODbL) via scripts/prepare_graph.py",
            "resolution": "Segment-level demo network (20 junctions)",
            "retrieved_at": SNAPSHOT_CREATED,
            "reliability": 0.90,
            "provenance_url": "https://www.openstreetmap.org/copyright",
            "is_synthetic": True,
        },
        {
            "id": "src-demo-incidents",
            "provider": "Synthetic Fixture — Incident History Proxy",
            "license": "Synthetic demo only (not real MoRTH records)",
            "resolution": "Per directed edge",
            "retrieved_at": SNAPSHOT_CREATED,
            "reliability": 0.82,
            "provenance_url": "https://data.gov.in/",
            "is_synthetic": True,
        },
        {
            "id": "src-demo-surface",
            "provider": "Synthetic Fixture — Road Surface & Pothole Proxy",
            "license": "Synthetic demo only",
            "resolution": "Per directed edge",
            "retrieved_at": SNAPSHOT_CREATED,
            "reliability": 0.84,
            "provenance_url": "https://www.openstreetmap.org/copyright",
            "is_synthetic": True,
        },
        {
            "id": "src-demo-lighting",
            "provider": "Synthetic Fixture — Street Lighting Proxy",
            "license": "Synthetic demo only",
            "resolution": "Per directed edge (mode/time dependent)",
            "retrieved_at": SNAPSHOT_CREATED,
            "reliability": 0.78,
            "provenance_url": "https://www.openstreetmap.org/copyright",
            "is_synthetic": True,
        },
        {
            "id": "src-demo-weather",
            "provider": "Synthetic Fixture — Baseline Weather Hazard",
            "license": "Synthetic demo only",
            "resolution": "City-wide pilot snapshot",
            "retrieved_at": SNAPSHOT_CREATED,
            "reliability": 0.75,
            "provenance_url": "https://open-meteo.com/",
            "is_synthetic": True,
        },
    ]

    facilities = [
        {
            "id": "fac-h1",
            "name": "Government Medical College & Hospital (Ghati)",
            "category": "hospital",
            "lat": 19.8879,
            "lon": 75.3156,
            "address_hint": "University Rd, Panchakki area",
            "source_id": "src-demo-graph",
            "observed_at": SNAPSHOT_CREATED,
            "note": "Demo mapped location only; live availability not verified.",
        },
        {
            "id": "fac-h2",
            "name": "Seth Nandlal Dhoot Hospital (Demo Ref)",
            "category": "hospital",
            "lat": 19.8738,
            "lon": 75.3602,
            "address_hint": "Jalna Rd, Chikalthana corridor",
            "source_id": "src-demo-graph",
            "observed_at": SNAPSHOT_CREATED,
            "note": "Demo mapped location only; live availability not verified.",
        },
        {
            "id": "fac-h3",
            "name": "MGM Medical Center & Hospital (Demo Ref)",
            "category": "hospital",
            "lat": 19.8794,
            "lon": 75.3510,
            "address_hint": "N-6, CIDCO",
            "source_id": "src-demo-graph",
            "observed_at": SNAPSHOT_CREATED,
            "note": "Demo mapped location only; live availability not verified.",
        },
        {
            "id": "fac-p1",
            "name": "Kranti Chowk Police Station (Demo Ref)",
            "category": "police",
            "lat": 19.8758,
            "lon": 75.3272,
            "address_hint": "Near Kranti Chowk",
            "source_id": "src-demo-graph",
            "observed_at": SNAPSHOT_CREATED,
            "note": "Demo mapped location only; status unknown.",
        },
        {
            "id": "fac-p2",
            "name": "CIDCO Police Station (Demo Ref)",
            "category": "police",
            "lat": 19.8788,
            "lon": 75.3562,
            "address_hint": "Near CIDCO Bus Stand",
            "source_id": "src-demo-graph",
            "observed_at": SNAPSHOT_CREATED,
            "note": "Demo mapped location only; status unknown.",
        },
        {
            "id": "fac-p3",
            "name": "Begumpura Police Station (Demo Ref)",
            "category": "police",
            "lat": 19.8961,
            "lon": 75.3134,
            "address_hint": "University Rd, Begumpura",
            "source_id": "src-demo-graph",
            "observed_at": SNAPSHOT_CREATED,
            "note": "Demo mapped location only; status unknown.",
        },
    ]

    landmarks = [
        {"id": "lm_bamu", "name": "Campus Gate (Dr. BAMU)", "short_label": "Campus gate", "lat": 19.9016, "lon": 75.3118, "description": "North-west university entrance"},
        {"id": "lm_library", "name": "City Library / Town Hall", "short_label": "City library", "lat": 19.8878, "lon": 75.3245, "description": "Central civic junction"},
        {"id": "lm_kranti", "name": "Kranti Chowk", "short_label": "Kranti Chowk", "lat": 19.8762, "lon": 75.3282, "description": "Central arterial intersection"},
        {"id": "lm_station", "name": "Aurangabad Railway Station", "short_label": "Railway station", "lat": 19.8615, "lon": 75.3110, "description": "South-west transit hub"},
        {"id": "lm_cidco", "name": "CIDCO Bus Stand / Cannaught", "short_label": "CIDCO Bus Stand", "lat": 19.8775, "lon": 75.3575, "description": "Eastern commercial hub"},
        {"id": "lm_prozone", "name": "Prozone Mall / API Corner", "short_label": "Prozone Mall", "lat": 19.8732, "lon": 75.3672, "description": "East Jalna Road corridor"},
        {"id": "lm_airport", "name": "Chikalthana Airport Corridor", "short_label": "Airport corridor", "lat": 19.8660, "lon": 75.3802, "description": "Far-east airport road"},
        {"id": "lm_sutgirni", "name": "Sutgirni Chowk / Garkheda", "short_label": "Sutgirni Chowk", "lat": 19.8612, "lon": 75.3488, "description": "South-east residential junction"},
    ]

    snapshot = {
        "snapshot": {
            "id": "demo-csn-2026-12-21-v1",
            "graph_version": "csn-demo-graph-v1.0",
            "evidence_version": "synthetic-fixtures-v1.0",
            "created_at": SNAPSHOT_CREATED,
            "model_version": "carre-v1.0.0-baseline",
            "is_synthetic": True,
        },
        "pilot_area": "Chhatrapati Sambhajinagar (Bounded Demo Pilot)",
        "bounds": {
            "min_lat": 19.8400,
            "max_lat": 19.9150,
            "min_lon": 75.2950,
            "max_lon": 75.3900,
        },
        "nodes": NODES,
        "edges": edges,
        "evidence": evidence,
        "limited_evidence": limited_evidence,
        "sources": sources,
        "facilities": facilities,
        "landmarks": landmarks,
        "limitations": [
            "All hazard, lighting, surface, weather, and incident values are synthetic demo fixtures.",
            "Segment S-12 intentionally carries an expired surface record to verify expiry handling.",
            "Drive mode v1.0 only; walking and two-wheeler graphs require separate validation.",
            "Candidate search across lambda values is approximate, not globally optimal under the detour cap.",
            "Mapped emergency facilities do not confirm live availability, staffing, or reachability.",
            "Scores are relative risk proxies — never probabilities of injury or safety guarantees.",
        ],
    }

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")

    manifest = {
        "snapshot_file": "demo_graph_snapshot.json",
        "snapshot_id": snapshot["snapshot"]["id"],
        "is_synthetic": True,
        "node_count": len(NODES),
        "edge_count": len(edges),
        "closed_edges": sum(1 for e in edges if e["is_closed"]),
        "facility_count": len(facilities),
        "note": "Generated by scripts/build_demo_snapshot.py — safe to commit (no licensed external data).",
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    SOURCES_PATH.parent.mkdir(parents=True, exist_ok=True)
    SOURCES_PATH.write_text(json.dumps({"sources": sources}, indent=2), encoding="utf-8")

    print(f"Wrote {OUT_PATH} ({len(NODES)} nodes, {len(edges)} edges, {len(facilities)} facilities)")


if __name__ == "__main__":
    build_snapshot()
