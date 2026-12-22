"""Offline OpenStreetMap road-graph snapshot builder for SafeRoute AI (Phase 1 Enhanced).

Downloads a bounded road network for Chhatrapati Sambhajinagar via OSMnx, extracts
real OSM tags (lit, surface, smoothness, maxspeed, highway, oneway), maps only
OBSERVED tags to CARRE evidence (missing tags remain unobserved so q_i=0), and writes
a lightweight JSON snapshot for FastAPI.

Requires optional dependencies:
    pip install -r scripts/requirements-graph.txt

Usage:
    python scripts/prepare_graph.py --mode drive --output data/runtime/osm_csn_drive.json
    python scripts/prepare_graph.py --mode walk --output data/runtime/osm_csn_walk.json
    python scripts/prepare_graph.py --mode two_wheeler --output data/runtime/osm_csn_2w.json
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

# Conservative tag -> normalized hazard [0, 1] mappings (explicitly provisional).
LIT_HAZARD_MAP: dict[str, tuple[float, float]] = {
    # value: (hazard_0_1, quality_0_1)
    "yes": (0.15, 0.72),
    "24/7": (0.12, 0.75),
    "sunset-sunrise": (0.15, 0.72),
    "automatic": (0.20, 0.65),
    "limited": (0.55, 0.60),
    "no": (0.82, 0.75),
    "disused": (0.85, 0.70),
}

SURFACE_HAZARD_MAP: dict[str, float] = {
    "asphalt": 0.16,
    "concrete": 0.18,
    "paved": 0.22,
    "paving_stones": 0.30,
    "sett": 0.38,
    "compacted": 0.48,
    "fine_gravel": 0.54,
    "cobblestone": 0.58,
    "unpaved": 0.72,
    "gravel": 0.70,
    "dirt": 0.80,
    "earth": 0.80,
    "mud": 0.90,
    "sand": 0.85,
}

SMOOTHNESS_HAZARD_MAP: dict[str, float] = {
    "excellent": 0.08,
    "good": 0.18,
    "intermediate": 0.40,
    "bad": 0.68,
    "very_bad": 0.84,
    "horrible": 0.92,
    "very_horrible": 0.96,
    "impassable": 1.0,
}


def _first_str(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, list):
        return str(val[0]).strip().lower() if val else None
    return str(val).strip().lower()


def _parse_maxspeed(val: Any) -> float | None:
    raw = _first_str(val)
    if not raw:
        return None
    digits = "".join(ch for ch in raw if ch.isdigit() or ch == ".")
    if not digits:
        return None
    try:
        speed = float(digits)
    except ValueError:
        return None
    if "mph" in raw:
        speed *= 1.60934
    return round(speed, 1) if 5.0 <= speed <= 140.0 else None


def map_osm_lighting_evidence(lit_tag: Any, observed_at: str, expires_at: str) -> dict[str, Any] | None:
    val = _first_str(lit_tag)
    if not val or val not in LIT_HAZARD_MAP:
        return None
    hazard, quality = LIT_HAZARD_MAP[val]
    return {
        "value": hazard,
        "quality": quality,
        "is_synthetic": False,
        "observed_at": observed_at,
        "expires_at": expires_at,
        "source_id": "src-osm-tags",
    }


def map_osm_surface_evidence(
    surface_tag: Any,
    smoothness_tag: Any,
    observed_at: str,
    expires_at: str,
) -> dict[str, Any] | None:
    surf = _first_str(surface_tag)
    smooth = _first_str(smoothness_tag)
    vals: list[float] = []
    if surf and surf in SURFACE_HAZARD_MAP:
        vals.append(SURFACE_HAZARD_MAP[surf])
    if smooth and smooth in SMOOTHNESS_HAZARD_MAP:
        vals.append(SMOOTHNESS_HAZARD_MAP[smooth])
    if not vals:
        return None
    # Smoothness carries slightly stronger signal when both are present.
    hazard = sum(vals) / len(vals)
    quality = 0.72 if len(vals) == 2 else 0.56
    return {
        "value": round(hazard, 3),
        "quality": quality,
        "is_synthetic": False,
        "observed_at": observed_at,
        "expires_at": expires_at,
        "source_id": "src-osm-tags",
    }


def build_osm_snapshot(
    min_lat: float,
    max_lat: float,
    min_lon: float,
    max_lon: float,
    mode: str,
    output_path: Path,
) -> None:
    try:
        import osmnx as ox
    except ImportError as exc:
        raise SystemExit(
            "OSMnx is not installed. Run: pip install -r scripts/requirements-graph.txt"
        ) from exc

    network_type = "walk" if mode == "walk" else "drive"
    print(f"Downloading OSM {network_type} graph for mode='{mode}' bbox=({min_lat},{max_lat},{min_lon},{max_lon})...")
    graph = ox.graph_from_bbox(
        bbox=(min_lon, min_lat, max_lon, max_lat),
        network_type=network_type,
        simplify=True,
    )
    if network_type == "drive":
        graph = ox.add_edge_speeds(graph)
        graph = ox.add_edge_travel_times(graph)

    nodes = [
        {
            "id": str(node_id),
            "label": str(node_id),
            "lat": round(float(data["y"]), 6),
            "lon": round(float(data["x"]), 6),
        }
        for node_id, data in graph.nodes(data=True)
    ]

    edges = []
    evidence = {}
    edge_counter = 1
    lit_observed = 0
    surf_observed = 0
    now_utc = datetime.now(timezone.utc)
    created_at = now_utc.isoformat()
    expires_at = (now_utc + timedelta(days=90)).isoformat()

    for u, v, key, data in graph.edges(keys=True, data=True):
        length_m = float(data.get("length", 50.0))
        if mode == "walk":
            travel_min = max(0.1, (length_m / 1000.0) / 4.8 * 60.0)
        else:
            travel_sec = float(data.get("travel_time", length_m / 8.33))
            travel_min = max(0.05, travel_sec / 60.0)

        name_val = data.get("name", f"OSM Edge {edge_counter}")
        if isinstance(name_val, list):
            name_val = " / ".join(str(x) for x in name_val)

        if "geometry" in data and data["geometry"] is not None:
            geom = [[round(float(x), 6), round(float(y), 6)] for x, y in data["geometry"].coords]
        else:
            nu = graph.nodes[u]
            nv = graph.nodes[v]
            geom = [
                [round(float(nu["x"]), 6), round(float(nu["y"]), 6)],
                [round(float(nv["x"]), 6), round(float(nv["y"]), 6)],
            ]

        eid = f"OSM-{edge_counter:05d}"
        edge_counter += 1

        highway = _first_str(data.get("highway"))
        oneway = bool(data.get("oneway", False))
        maxspeed_kmh = _parse_maxspeed(data.get("maxspeed"))
        lit_tag = _first_str(data.get("lit"))
        surface_tag = _first_str(data.get("surface"))
        smoothness_tag = _first_str(data.get("smoothness"))
        lanes_tag = _first_str(data.get("lanes"))
        sidewalk_tag = _first_str(data.get("sidewalk"))
        incline_tag = _first_str(data.get("incline"))
        access_tag = _first_str(data.get("access"))
        bridge_tag = _first_str(data.get("bridge"))
        tunnel_tag = _first_str(data.get("tunnel"))
        maxspeed_raw = _first_str(data.get("maxspeed"))

        edges.append(
            {
                "edge_id": eid,
                "u": str(u),
                "v": str(v),
                "key": int(key),
                "name": str(name_val),
                "length_m": round(length_m, 1),
                "travel_min": round(travel_min, 3),
                "mode": mode,
                "access": [mode] if mode != "two_wheeler" else ["drive", "two_wheeler"],
                "is_closed": False,
                "highway": highway,
                "oneway": oneway,
                "maxspeed_kmh": maxspeed_kmh,
                "osm_tags": {
                    "highway": highway,
                    "surface": surface_tag,
                    "smoothness": smoothness_tag,
                    "lit": lit_tag,
                    "maxspeed": maxspeed_raw,
                    "lanes": lanes_tag,
                    "sidewalk": sidewalk_tag,
                    "incline": incline_tag,
                    "access": access_tag,
                    "oneway": oneway,
                    "bridge": bridge_tag,
                    "tunnel": tunnel_tag,
                },
                "geometry": geom,
            }
        )

        # Populate ONLY observed OSM tag evidence — missing tags stay absent so CARRE sets q_i = 0!
        edge_ev: dict[str, Any] = {}
        lit_ev = map_osm_lighting_evidence(lit_tag, created_at, expires_at)
        if lit_ev is not None:
            edge_ev["lighting"] = lit_ev
            lit_observed += 1

        surf_ev = map_osm_surface_evidence(surface_tag, smoothness_tag, created_at, expires_at)
        if surf_ev is not None:
            edge_ev["road_surface"] = surf_ev
            surf_observed += 1

        # Accident history is NEVER invented from OSM; join licensed MoRTH/local records separately.
        evidence[eid] = edge_ev

    snapshot = {
        "snapshot": {
            "id": f"osm-csn-{mode}-{now_utc.strftime('%Y%m%d')}",
            "graph_version": f"osm-{mode}-v1",
            "evidence_version": "osm-tags-only-v1",
            "created_at": created_at,
            "model_version": "carre-v1.0.0-baseline",
            "is_synthetic": False,
        },
        "pilot_area": f"Chhatrapati Sambhajinagar (OpenStreetMap {mode} graph)",
        "bounds": {
            "min_lat": min_lat,
            "max_lat": max_lat,
            "min_lon": min_lon,
            "max_lon": max_lon,
        },
        "nodes": nodes,
        "edges": edges,
        "evidence": evidence,
        "limited_evidence": {},
        "sources": [
            {
                "id": "src-osm-tags",
                "provider": "OpenStreetMap contributors (geometry + lit/surface/smoothness tags)",
                "license": "ODbL 1.0 (https://www.openstreetmap.org/copyright)",
                "resolution": "Road segment",
                "retrieved_at": created_at,
                "reliability": 0.78,
                "provenance_url": "https://www.openstreetmap.org/copyright",
                "is_synthetic": False,
            }
        ],
        "facilities": [],
        "landmarks": [],
        "limitations": [
            "OSM lit/surface/smoothness tag coverage is incomplete; missing segments remain unobserved (q=0).",
            "Accident history is unpopulated until lawful geocoded incident records are joined.",
            "Live weather is overlaid at runtime from Open-Meteo (city-scale resolution).",
        ],
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(snapshot), encoding="utf-8")
    total = len(edges)
    print(
        f"Saved {output_path} ({len(nodes)} nodes, {total} edges | "
        f"lit observed: {lit_observed}/{total} [{lit_observed / max(1, total) * 100:.1f}%], "
        f"surface/smoothness observed: {surf_observed}/{total} [{surf_observed / max(1, total) * 100:.1f}%])"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Build offline OSM graph snapshot for SafeRoute AI.")
    parser.add_argument("--mode", choices=["drive", "two_wheeler", "walk"], default="drive")
    parser.add_argument("--min-lat", type=float, default=19.8400)
    parser.add_argument("--max-lat", type=float, default=19.9150)
    parser.add_argument("--min-lon", type=float, default=75.2950)
    parser.add_argument("--max-lon", type=float, default=75.3900)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/runtime/osm_csn_snapshot.json"),
    )
    args = parser.parse_args()
    build_osm_snapshot(args.min_lat, args.max_lat, args.min_lon, args.max_lon, args.mode, args.output)


if __name__ == "__main__":
    main()
