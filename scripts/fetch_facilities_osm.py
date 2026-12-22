"""Fetch real hospitals & police stations from OpenStreetMap Overpass API (free, no key).

Saves data/runtime/osm_facilities.json, which the FastAPI backend automatically loads
(via FACILITIES_PATH) to replace demo facility references while keeping the explicit
'availability not verified' warning.

Usage:
    python scripts/fetch_facilities_osm.py
    python scripts/fetch_facilities_osm.py --output data/runtime/osm_facilities.json
"""

from __future__ import annotations

import argparse
import json
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

OVERPASS_MIRRORS = (
    "https://overpass-api.de/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
USER_AGENT = "SafeRouteAI-NaviSentinels/1.0 (decision-support pilot)"


def fetch_facilities_nominatim(
    min_lat: float,
    max_lat: float,
    min_lon: float,
    max_lon: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fallback fetcher using OpenStreetMap Nominatim when Overpass mirrors return 502/timeouts."""
    import time as _time

    retrieved_at = datetime.now(timezone.utc).isoformat()
    viewbox = f"{min_lon},{max_lat},{max_lon},{min_lat}"
    queries = (
        ("hospital", "hospital Chhatrapati Sambhajinagar"),
        ("hospital", "hospital Aurangabad Maharashtra"),
        ("police", "police station Chhatrapati Sambhajinagar"),
        ("police", "police station Aurangabad Maharashtra"),
    )
    facilities: list[dict[str, Any]] = []
    seen_names: set[tuple[str, str]] = set()

    for category, q in queries:
        params = urllib.parse.urlencode(
            {
                "q": q,
                "format": "json",
                "limit": 15,
                "bounded": 1,
                "viewbox": viewbox,
                "addressdetails": 1,
            }
        )
        url = f"https://nominatim.openstreetmap.org/search?{params}"
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                rows = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            print(f"  Nominatim query '{q}' failed: {exc}")
            continue
        for el in rows:
            name = (el.get("name") or (el.get("display_name") or "").split(",")[0]).strip()
            if not name:
                continue
            lat = float(el["lat"])
            lon = float(el["lon"])
            if not (min_lat <= lat <= max_lat and min_lon <= lon <= max_lon):
                continue
            dedupe_key = (category, name.lower())
            if dedupe_key in seen_names:
                continue
            seen_names.add(dedupe_key)
            addr = el.get("address") or {}
            hint = ", ".join(
                str(addr[k])
                for k in ("road", "suburb", "neighbourhood", "city_district")
                if addr.get(k)
            ) or "Chhatrapati Sambhajinagar (OSM)"
            facilities.append(
                {
                    "id": f"osm-{el.get('osm_type', 'node')}-{el.get('osm_id', len(facilities))}",
                    "name": name,
                    "category": category,
                    "lat": round(lat, 6),
                    "lon": round(lon, 6),
                    "address_hint": hint,
                    "source_id": "src-osm-nominatim",
                    "observed_at": retrieved_at,
                    "is_verified": False,
                    "note": "Real OSM mapped location via Nominatim; live availability/staffing is not verified.",
                }
            )
        _time.sleep(1.1)

    source_meta = {
        "id": "src-osm-nominatim",
        "provider": "OpenStreetMap Nominatim (hospitals & police)",
        "license": "ODbL 1.0 (https://www.openstreetmap.org/copyright)",
        "resolution": "Point / building centroid",
        "retrieved_at": retrieved_at,
        "reliability": 0.80,
        "provenance_url": "https://nominatim.openstreetmap.org/",
        "is_synthetic": False,
    }
    return facilities, source_meta


def fetch_facilities(
    min_lat: float,
    max_lat: float,
    min_lon: float,
    max_lon: float,
    output_path: Path,
) -> None:
    query = f"""
    [out:json][timeout:25];
    (
      node["amenity"="hospital"]({min_lat},{min_lon},{max_lat},{max_lon});
      way["amenity"="hospital"]({min_lat},{min_lon},{max_lat},{max_lon});
      node["amenity"="police"]({min_lat},{min_lon},{max_lat},{max_lon});
      way["amenity"="police"]({min_lat},{min_lon},{max_lat},{max_lon});
    );
    out center 100;
    """
    body = urllib.parse.urlencode({"data": query}).encode("utf-8")
    payload = None
    last_err: Exception | None = None

    for endpoint in OVERPASS_MIRRORS:
        print(f"Querying {endpoint} for hospitals & police in ({min_lat},{min_lon})–({max_lat},{max_lon})...")
        req = urllib.request.Request(
            endpoint,
            data=body,
            headers={"User-Agent": USER_AGENT, "Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            break
        except Exception as exc:
            last_err = exc
            print(f"  Mirror failed ({type(exc).__name__}: {exc}); trying next mirror...")

    if payload is None:
        print("All Overpass mirrors unavailable; falling back to OpenStreetMap Nominatim...")
        facilities, source_meta = fetch_facilities_nominatim(min_lat, max_lat, min_lon, max_lon)
        if not facilities:
            raise SystemExit(f"Overpass and Nominatim failed to fetch facilities. Last Overpass error: {last_err}")
        out_doc = {"source": source_meta, "facilities": facilities}
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(out_doc, indent=2), encoding="utf-8")
        h_count = sum(1 for f in facilities if f["category"] == "hospital")
        p_count = sum(1 for f in facilities if f["category"] == "police")
        print(f"Saved {output_path} via Nominatim ({h_count} hospitals, {p_count} police stations).")
        return

    retrieved_at = datetime.now(timezone.utc).isoformat()
    facilities: list[dict[str, Any]] = []
    seen_names: set[tuple[str, str]] = set()

    for el in payload.get("elements", []):
        tags = el.get("tags") or {}
        category = tags.get("amenity")
        if category not in ("hospital", "police"):
            continue
        name = tags.get("name") or tags.get("name:en")
        if not name:
            continue
        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lon = el.get("lon") or (el.get("center") or {}).get("lon")
        if lat is None or lon is None:
            continue

        dedupe_key = (category, str(name).strip().lower())
        if dedupe_key in seen_names:
            continue
        seen_names.add(dedupe_key)

        addr_parts = [
            tags.get(k)
            for k in ("addr:street", "addr:suburb", "addr:district")
            if tags.get(k)
        ]
        addr_hint = ", ".join(str(p) for p in addr_parts) or "Chhatrapati Sambhajinagar (OSM)"

        facilities.append(
            {
                "id": f"osm-{el.get('type', 'node')}-{el.get('id')}",
                "name": str(name).strip(),
                "category": category,
                "lat": round(float(lat), 6),
                "lon": round(float(lon), 6),
                "address_hint": addr_hint,
                "source_id": "src-osm-overpass",
                "observed_at": retrieved_at,
                "note": "Real OSM mapped location; live availability/staffing is not verified.",
            }
        )

    out_doc = {
        "source": {
            "id": "src-osm-overpass",
            "provider": "OpenStreetMap Overpass API (hospitals & police)",
            "license": "ODbL 1.0 (https://www.openstreetmap.org/copyright)",
            "resolution": "Point / building centroid",
            "retrieved_at": retrieved_at,
            "reliability": 0.80,
            "provenance_url": "https://overpass-api.de/",
            "is_synthetic": False,
        },
        "facilities": facilities,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(out_doc, indent=2), encoding="utf-8")
    h_count = sum(1 for f in facilities if f["category"] == "hospital")
    p_count = sum(1 for f in facilities if f["category"] == "police")
    print(f"Saved {output_path} ({h_count} hospitals, {p_count} police stations).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch real OSM emergency facilities for SafeRoute AI.")
    parser.add_argument("--min-lat", type=float, default=19.8400)
    parser.add_argument("--max-lat", type=float, default=19.9150)
    parser.add_argument("--min-lon", type=float, default=75.2950)
    parser.add_argument("--max-lon", type=float, default=75.3900)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/runtime/osm_facilities.json"),
    )
    args = parser.parse_args()
    fetch_facilities(args.min_lat, args.max_lat, args.min_lon, args.max_lon, args.output)


if __name__ == "__main__":
    main()
