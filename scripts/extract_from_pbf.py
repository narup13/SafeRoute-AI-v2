"""Offline Geofabrik .osm.pbf extractor — eliminates public Overpass 502 / timeout failures.

Download the regional India extract once from:
    https://download.geofabrik.de/asia/india/western-zone.html

Then extract real Chhatrapati Sambhajinagar:
  - drive road graph (with lit/surface/smoothness/maxspeed tags)
  - walk pedestrian graph
  - hospitals & police stations (with observed_at timestamp, availability unverified)

Requires optional dependency:
    pip install pyrosm

Usage:
    python scripts/extract_from_pbf.py ^
        --pbf data/raw/western-zone-latest.osm.pbf ^
        --output-dir data/runtime
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from prepare_graph import map_osm_lighting_evidence, map_osm_surface_evidence  # noqa: E402


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def extract_all(
    pbf_path: Path,
    output_dir: Path,
    min_lat: float,
    max_lat: float,
    min_lon: float,
    max_lon: float,
) -> None:
    try:
        from pyrosm import OSM
    except ImportError as exc:
        raise SystemExit(
            "pyrosm is not installed. Run: pip install pyrosm\n"
            "Download western-zone-latest.osm.pbf from https://download.geofabrik.de/asia/india/western-zone.html"
        ) from exc

    if not pbf_path.exists():
        raise SystemExit(f"PBF file not found: {pbf_path}")

    bbox = [min_lon, min_lat, max_lon, max_lat]
    osm = OSM(str(pbf_path), bounding_box=bbox)
    now_utc = datetime.now(timezone.utc)
    created_at = now_utc.isoformat()
    expires_at = (now_utc + timedelta(days=90)).isoformat()

    output_dir.mkdir(parents=True, exist_ok=True)

    # 1. Extract drive & walk graphs cleanly offline (zero Overpass timeouts!)
    for mode, network_type, default_kmh in (("drive", "driving", 30.0), ("walk", "walking", 4.8)):
        print(f"Extracting {mode} network from {pbf_path.name}...")
        nodes_gdf, edges_gdf = osm.get_network(nodes=True, network_type=network_type)
        if nodes_gdf is None or edges_gdf is None or len(edges_gdf) == 0:
            print(f"  No edges found for {mode}; skipping.")
            continue

        nodes = [
            {
                "id": str(row["id"]),
                "label": str(row["id"]),
                "lat": round(float(row["lat"]), 6),
                "lon": round(float(row["lon"]), 6),
            }
            for _, row in nodes_gdf.iterrows()
        ]

        edges: list[dict[str, Any]] = []
        evidence: dict[str, dict[str, Any]] = {}
        lit_obs = 0
        surf_obs = 0

        for idx, row in enumerate(edges_gdf.itertuples(), start=1):
            geom_obj = getattr(row, "geometry", None)
            if geom_obj is None:
                continue
            coords = [[round(float(x), 6), round(float(y), 6)] for x, y in geom_obj.coords]
            if len(coords) < 2:
                continue
            length_m = float(getattr(row, "length", 0.0) or 0.0)
            if length_m <= 0:
                length_m = max(10.0, haversine_m(coords[0][1], coords[0][0], coords[-1][1], coords[-1][0]))

            travel_min = max(0.05, (length_m / 1000.0) / default_kmh * 60.0)
            eid = f"PBF-{mode[0].upper()}-{idx:05d}"
            edges.append(
                {
                    "edge_id": eid,
                    "u": str(getattr(row, "u")),
                    "v": str(getattr(row, "v")),
                    "key": 0,
                    "name": str(getattr(row, "name", None) or eid),
                    "length_m": round(length_m, 1),
                    "travel_min": round(travel_min, 3),
                    "mode": mode,
                    "access": [mode] if mode == "walk" else ["drive", "two_wheeler"],
                    "is_closed": False,
                    "geometry": coords,
                }
            )
            ev: dict[str, Any] = {}
            lit_ev = map_osm_lighting_evidence(getattr(row, "lit", None), created_at, expires_at)
            if lit_ev:
                ev["lighting"] = lit_ev
                lit_obs += 1
            surf_ev = map_osm_surface_evidence(
                getattr(row, "surface", None),
                getattr(row, "smoothness", None),
                created_at,
                expires_at,
            )
            if surf_ev:
                ev["road_surface"] = surf_ev
                surf_obs += 1
            evidence[eid] = ev

        snap_doc = {
            "snapshot": {
                "id": f"pbf-csn-{mode}-{now_utc.strftime('%Y%m%d')}",
                "graph_version": f"osm-pbf-{mode}-v1",
                "evidence_version": "osm-pbf-tags-v1",
                "created_at": created_at,
                "model_version": "carre-v1.0.0-baseline",
                "is_synthetic": False,
            },
            "pilot_area": f"Chhatrapati Sambhajinagar (Offline OSM PBF — {mode})",
            "bounds": {"min_lat": min_lat, "max_lat": max_lat, "min_lon": min_lon, "max_lon": max_lon},
            "nodes": nodes,
            "edges": edges,
            "evidence": evidence,
            "limited_evidence": {},
            "sources": [
                {
                    "id": "src-osm-pbf",
                    "provider": f"Geofabrik OSM PBF ({pbf_path.name})",
                    "license": "ODbL 1.0 (https://www.openstreetmap.org/copyright)",
                    "resolution": "Road segment",
                    "retrieved_at": created_at,
                    "reliability": 0.85,
                    "provenance_url": "https://download.geofabrik.de/asia/india/western-zone.html",
                    "is_synthetic": False,
                }
            ],
            "facilities": [],
            "landmarks": [],
            "limitations": [
                "Offline Geofabrik PBF extract: missing lit/surface tags remain unobserved (q=0).",
                "Join lawful incident data via scripts/ingest_incidents.py.",
            ],
        }
        out_file = output_dir / f"osm_csn_{mode}.json"
        out_file.write_text(json.dumps(snap_doc), encoding="utf-8")
        print(f"  Saved {out_file} ({len(nodes)} nodes, {len(edges)} edges | lit={lit_obs}, surface={surf_obs})")

    # 2. Extract hospitals & police stations offline
    print("Extracting hospitals & police stations from PBF...")
    pois = osm.get_pois(custom_filter={"amenity": ["hospital", "police"]})
    facilities: list[dict[str, Any]] = []
    if pois is not None and len(pois) > 0:
        for _, row in pois.iterrows():
            name = row.get("name")
            if not name or not isinstance(name, str):
                continue
            geom = row.get("geometry")
            if geom is None:
                continue
            pt = geom.centroid if geom.geom_type != "Point" else geom
            cat = str(row.get("amenity"))
            if cat not in ("hospital", "police"):
                continue
            facilities.append(
                {
                    "id": f"pbf-{row.get('id', len(facilities))}",
                    "name": name.strip(),
                    "category": cat,
                    "lat": round(float(pt.y), 6),
                    "lon": round(float(pt.x), 6),
                    "address_hint": "Chhatrapati Sambhajinagar (OSM PBF)",
                    "source_id": "src-osm-pbf-pois",
                    "observed_at": created_at,
                    "note": "Offline OSM PBF mapped location; live availability not verified.",
                }
            )
    fac_path = output_dir / "osm_facilities.json"
    fac_path.write_text(
        json.dumps(
            {
                "source": {
                    "id": "src-osm-pbf-pois",
                    "provider": f"Geofabrik OSM PBF POIs ({pbf_path.name})",
                    "license": "ODbL 1.0 (https://www.openstreetmap.org/copyright)",
                    "resolution": "Point / centroid",
                    "retrieved_at": created_at,
                    "reliability": 0.85,
                    "provenance_url": "https://download.geofabrik.de/asia/india/western-zone.html",
                    "is_synthetic": False,
                },
                "facilities": facilities,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"  Saved {fac_path} ({len(facilities)} facilities)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract drive, walk, and emergency POIs from Geofabrik .osm.pbf offline.")
    parser.add_argument("--pbf", type=Path, required=True, help="Path to local western-zone-latest.osm.pbf")
    parser.add_argument("--output-dir", type=Path, default=Path("data/runtime"))
    parser.add_argument("--min-lat", type=float, default=19.8400)
    parser.add_argument("--max-lat", type=float, default=19.9150)
    parser.add_argument("--min-lon", type=float, default=75.2950)
    parser.add_argument("--max-lon", type=float, default=75.3900)
    args = parser.parse_args()
    extract_all(args.pbf, args.output_dir, args.min_lat, args.max_lat, args.min_lon, args.max_lon)


if __name__ == "__main__":
    main()
