"""Ingest lawful, geocoded accident/incident CSV records into a SafeRoute AI snapshot.

Strict integrity rules (Core Doc 01 & 02):
  - Never fabricates or extrapolates scores onto roads without incident records.
  - Untouched roads remain missing (q_i = 0) so CARRE uses prior p=0.5 and suppresses weak recs.
  - Normalizes incident counts by traffic_volume (exposure) when provided; otherwise explicitly
    flags exposure_bias in edge provenance & snapshot limitations.

Usage:
    python scripts/ingest_incidents.py ^
        --snapshot data/runtime/osm_csn_drive.json ^
        --csv path/to/lawful_incidents.csv ^
        --source-name "MoRTH / Local Police Geocoded Extract" ^
        --license "OGDL-India" ^
        --output data/runtime/osm_csn_drive_with_incidents.json
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def parse_severity(raw: str | None) -> float:
    if raw is None or not str(raw).strip():
        return 0.5
    val = float(str(raw).strip())
    if 0.0 <= val <= 1.0:
        return val
    # Map 1..5 severity scale to normalized [0.2, 1.0]
    return max(0.1, min(1.0, val / 5.0))


def _edge_midpoint(edge: dict[str, Any], node_map: dict[str, tuple[float, float]]) -> tuple[float, float] | None:
    geom = edge.get("geometry")
    if isinstance(geom, list) and len(geom) >= 2:
        mid = geom[len(geom) // 2]
        return (float(mid[1]), float(mid[0]))
    u = node_map.get(str(edge.get("u")))
    v = node_map.get(str(edge.get("v")))
    if u and v:
        return ((u[0] + v[0]) / 2.0, (u[1] + v[1]) / 2.0)
    return None


def ingest_incidents(
    snapshot_path: Path,
    csv_path: Path,
    output_path: Path,
    *,
    source_id: str = "src-official-incidents",
    source_name: str = "Official Geocoded Incident Extract",
    license_name: str = "Verify dataset license before publishing",
    max_snap_m: float = 150.0,
    ttl_days: int = 365,
) -> dict[str, Any]:
    raw = json.loads(snapshot_path.read_text(encoding="utf-8"))
    node_map = {str(n["id"]): (float(n["lat"]), float(n["lon"])) for n in raw.get("nodes", [])}

    edge_points: list[tuple[str, float, float, float]] = []
    for edge in raw.get("edges", []):
        pt = _edge_midpoint(edge, node_map)
        if pt is not None:
            edge_points.append((str(edge["edge_id"]), pt[0], pt[1], max(1.0, float(edge.get("length_m", 100.0)))))

    # Read lawful CSV rows (ignore blank lines and '#' comment lines)
    matched_by_edge: dict[str, list[dict[str, Any]]] = defaultdict(list)
    total_rows = 0
    unmatched_rows = 0
    had_exposure_count = 0

    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        clean_lines = [line for line in fh if line.strip() and not line.lstrip().startswith("#")]
    reader = csv.DictReader(clean_lines)
    required = {"lat", "lon"}
    if not reader.fieldnames or not required.issubset({c.strip().lower() for c in reader.fieldnames}):
        raise SystemExit("CSV must contain at least 'lat' and 'lon' header columns.")

    for row in reader:
        norm_row = {k.strip().lower(): (v.strip() if isinstance(v, str) else v) for k, v in row.items() if k}
        try:
            lat = float(norm_row["lat"])
            lon = float(norm_row["lon"])
        except (TypeError, ValueError):
            continue
        total_rows += 1
        sev = parse_severity(norm_row.get("severity"))
        vol_raw = norm_row.get("traffic_volume")
        traffic_vol = float(vol_raw) if vol_raw not in (None, "") else None
        if traffic_vol is not None and traffic_vol > 0:
            had_exposure_count += 1

        # Snap to nearest road edge midpoint within max_snap_m
        best_id: str | None = None
        best_dist = float("inf")
        best_len = 100.0
        for eid, elat, elon, elen in edge_points:
            # Fast bounding pre-check (~0.002 deg ~= 220 m)
            if abs(lat - elat) > 0.003 or abs(lon - elon) > 0.003:
                continue
            d = haversine_m(lat, lon, elat, elon)
            if d < best_dist:
                best_dist = d
                best_id = eid
                best_len = elen

        if best_id is None or best_dist > max_snap_m:
            unmatched_rows += 1
            continue

        matched_by_edge[best_id].append(
            {
                "severity": sev,
                "traffic_volume": traffic_vol,
                "observed_at": norm_row.get("observed_at") or datetime.now(timezone.utc).isoformat(),
                "length_m": best_len,
            }
        )

    now_utc = datetime.now(timezone.utc)
    expires_at = (now_utc + timedelta(days=ttl_days)).isoformat()
    evidence: dict[str, dict[str, Any]] = raw.setdefault("evidence", {})

    # Compute raw or exposure-normalized scores ONLY on edges that actually had matched incidents.
    raw_scores: dict[str, tuple[float, bool, str]] = {}
    for eid, items in matched_by_edge.items():
        sev_sum = sum(x["severity"] for x in items)
        vols = [x["traffic_volume"] for x in items if x["traffic_volume"] and x["traffic_volume"] > 0]
        length_km = max(0.05, items[0]["length_m"] / 1000.0)
        latest_obs = max(str(x["observed_at"]) for x in items)

        if vols:
            avg_vol_k = max(0.1, (sum(vols) / len(vols)) / 1000.0)
            rate = sev_sum / (avg_vol_k * length_km)
            raw_scores[eid] = (rate, False, latest_obs)
        else:
            rate = sev_sum / length_km
            raw_scores[eid] = (rate, True, latest_obs)

    max_rate = max((v[0] for v in raw_scores.values()), default=1.0)
    unnormalized_edges = 0
    for eid, (rate, bias_flag, obs_ts) in raw_scores.items():
        norm_hazard = round(min(1.0, max(0.05, rate / max(max_rate, 1e-6))), 3)
        # Quality reflects whether exposure normalization was available.
        quality = 0.80 if not bias_flag else 0.58
        if bias_flag:
            unnormalized_edges += 1
        evidence.setdefault(eid, {})["accident_history"] = {
            "value": norm_hazard,
            "quality": quality,
            "is_synthetic": False,
            "observed_at": obs_ts,
            "expires_at": expires_at,
            "source_id": source_id,
            "exposure_bias": bias_flag,
        }

    # Update provenance & limitations honestly
    sources = raw.setdefault("sources", [])
    sources = [s for s in sources if s.get("id") != source_id]
    sources.append(
        {
            "id": source_id,
            "provider": source_name,
            "license": license_name,
            "resolution": f"Snapped to directed road edge (max {int(max_snap_m)} m)",
            "retrieved_at": now_utc.isoformat(),
            "reliability": 0.80 if unnormalized_edges == 0 else 0.62,
            "provenance_url": "https://data.gov.in/",
            "is_synthetic": False,
        }
    )
    raw["sources"] = sources

    lims: list[str] = raw.setdefault("limitations", [])
    bias_note = (
        f"Incident ingestion matched {total_rows - unmatched_rows}/{total_rows} records onto "
        f"{len(raw_scores)} edges ({unnormalized_edges} unnormalized for traffic volume — exposure bias flagged)."
    )
    lims.append(bias_note)
    lims.append("Roads without matched incident records remain unobserved (q=0); no scores are guessed.")

    stamp = now_utc.strftime("%Y%m%d-%H%M%S")
    raw["snapshot"]["id"] = f"{str(raw['snapshot']['id']).split('-inc-')[0]}-inc-{stamp}"
    raw["snapshot"]["evidence_version"] = f"incidents-{stamp}"
    raw["snapshot"]["created_at"] = now_utc.isoformat()
    raw["snapshot"]["is_synthetic"] = False

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(raw), encoding="utf-8")

    summary = {
        "total_rows": total_rows,
        "matched_rows": total_rows - unmatched_rows,
        "unmatched_rows": unmatched_rows,
        "edges_updated": len(raw_scores),
        "edges_exposure_bias_flagged": unnormalized_edges,
        "output_path": str(output_path),
    }
    print(json.dumps(summary, indent=2))
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest lawful geocoded incident CSV into SafeRoute AI snapshot.")
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-id", default="src-official-incidents")
    parser.add_argument("--source-name", default="Official Geocoded Incident Extract")
    parser.add_argument("--license", dest="license_name", default="Verify dataset license before publishing")
    parser.add_argument("--max-snap-m", type=float, default=150.0)
    parser.add_argument("--ttl-days", type=int, default=365)
    args = parser.parse_args()
    ingest_incidents(
        args.snapshot,
        args.csv,
        args.output,
        source_id=args.source_id,
        source_name=args.source_name,
        license_name=args.license_name,
        max_snap_m=args.max_snap_m,
        ttl_days=args.ttl_days,
    )


if __name__ == "__main__":
    main()
