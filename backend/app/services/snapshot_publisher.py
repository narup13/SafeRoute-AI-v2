"""Merge approved, unexpired hazard reports into a new versioned graph snapshot.

Only moderator-approved reports modify evidence — unverified pending submissions never
alter routes directly.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.routing.engine import haversine_m

# Map community hazard type -> CARRE factor and normalized hazard value
HAZARD_TO_FACTOR: dict[str, tuple[str, float, float]] = {
    # type: (factor_name, hazard_value_0_1, quality_0_1)
    "pothole": ("road_surface", 0.78, 0.80),
    "road_surface": ("road_surface", 0.82, 0.80),
    "poor_lighting": ("lighting", 0.84, 0.80),
    "flooding": ("weather", 0.88, 0.82),
    "obstruction": ("road_surface", 0.94, 0.85),
    "other": ("road_surface", 0.68, 0.70),
}


def _nearest_edge_id(raw_doc: dict[str, Any], lat: float, lon: float, max_m: float = 250.0) -> str | None:
    node_map = {str(n["id"]): (float(n["lat"]), float(n["lon"])) for n in raw_doc.get("nodes", [])}
    best_id: str | None = None
    best_d = float("inf")
    for edge in raw_doc.get("edges", []):
        u_pt = node_map.get(str(edge["u"]))
        v_pt = node_map.get(str(edge["v"]))
        if not u_pt or not v_pt:
            continue
        mid_lat = (u_pt[0] + v_pt[0]) / 2.0
        mid_lon = (u_pt[1] + v_pt[1]) / 2.0
        d = haversine_m(lat, lon, mid_lat, mid_lon)
        if d < best_d:
            best_d = d
            best_id = str(edge["edge_id"])
    return best_id if best_id and best_d <= max_m else None


def publish_verified_snapshot(
    base_snapshot_path: Path,
    output_dir: Path,
    approved_reports: list[dict[str, Any]],
) -> dict[str, Any]:
    """Read base snapshot, apply approved unexpired hazard reports, and write versioned snapshot JSON."""
    raw = json.loads(base_snapshot_path.read_text(encoding="utf-8"))
    evidence: dict[str, dict[str, Any]] = raw.setdefault("evidence", {})
    valid_edge_ids = {str(e["edge_id"]) for e in raw.get("edges", [])}

    now_utc = datetime.now(timezone.utc)
    stamp = now_utc.strftime("%Y%m%d-%H%M%S")
    base_id = str(raw["snapshot"]["id"]).split("-ver-")[0]
    new_snap_id = f"{base_id}-ver-{stamp}"
    new_ev_version = f"verified-reports-{stamp}"

    edges_touched: set[str] = set()
    merged_count = 0

    for report in approved_reports:
        edge_id = report.get("edge_id")
        if not edge_id or edge_id not in valid_edge_ids:
            lat = report.get("lat")
            lon = report.get("lon")
            if lat is not None and lon is not None:
                edge_id = _nearest_edge_id(raw, float(lat), float(lon))
        if not edge_id or edge_id not in valid_edge_ids:
            continue

        factor, hazard_val, quality_val = HAZARD_TO_FACTOR.get(
            str(report["type"]), ("road_surface", 0.72, 0.72)
        )
        edge_ev = evidence.setdefault(edge_id, {})
        existing = edge_ev.get(factor)
        # Keep the higher conservative hazard estimate if an existing higher hazard is already recorded
        final_val = hazard_val
        if existing and existing.get("value") is not None:
            final_val = max(float(existing["value"]), hazard_val)

        edge_ev[factor] = {
            "value": round(min(1.0, max(0.0, final_val)), 3),
            "quality": quality_val,
            "is_synthetic": False,
            "observed_at": report.get("reviewed_at") or now_utc.isoformat(),
            "expires_at": report["expires_at"],
            "source_id": "src-verified-community",
        }
        edges_touched.add(edge_id)
        merged_count += 1

    # Ensure verified community provenance source is listed
    sources: list[dict[str, Any]] = raw.setdefault("sources", [])
    if merged_count > 0 and not any(s.get("id") == "src-verified-community" for s in sources):
        sources.append(
            {
                "id": "src-verified-community",
                "provider": "SafeRoute AI Moderator-Verified Hazard Reports",
                "license": "Contributor-submitted (no personal identity stored)",
                "resolution": "Directed road segment",
                "retrieved_at": now_utc.isoformat(),
                "reliability": 0.80,
                "provenance_url": "https://github.com/",
                "is_synthetic": False,
            }
        )

    raw["snapshot"]["id"] = new_snap_id
    raw["snapshot"]["evidence_version"] = new_ev_version
    raw["snapshot"]["created_at"] = now_utc.isoformat()

    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / f"{new_snap_id}.json"
    out_path.write_text(json.dumps(raw), encoding="utf-8")

    return {
        "snapshot_id": new_snap_id,
        "evidence_version": new_ev_version,
        "output_path": str(out_path),
        "verified_reports_merged": merged_count,
        "edges_updated": len(edges_touched),
        "published_at": now_utc.isoformat(),
        "snapshot_meta": raw["snapshot"],
        "sources": sources,
    }
