"""Load versioned graph snapshot, evidence fixtures, sources, and emergency facilities."""

from __future__ import annotations

import gzip
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import networkx as nx

from app.risk.carre import FactorEvidence


@dataclass
class LoadedSnapshot:
    snapshot_meta: dict[str, Any]
    pilot_area: str
    bounds: dict[str, float]
    graph: nx.MultiDiGraph
    evidence_by_edge: dict[str, dict[str, FactorEvidence]]
    limited_evidence_by_edge: dict[str, dict[str, FactorEvidence]]
    sources: list[dict[str, Any]]
    facilities: list[dict[str, Any]]
    landmarks: list[dict[str, Any]]
    limitations: list[str]
    edge_lookup: dict[str, dict[str, Any]]


PRESERVED_OSM_TAGS: tuple[str, ...] = (
    "highway",
    "surface",
    "smoothness",
    "lit",
    "maxspeed",
    "lanes",
    "sidewalk",
    "incline",
    "access",
    "oneway",
    "bridge",
    "tunnel",
)


def _extract_osm_tags(edge: dict[str, Any]) -> dict[str, Any]:
    """Preserve relevant OSM attributes verbatim; missing tags stay None (never fabricated)."""
    raw_tags = edge.get("osm_tags")
    tags_src = raw_tags if isinstance(raw_tags, dict) else {}
    preserved: dict[str, Any] = {}
    for tag in PRESERVED_OSM_TAGS:
        if tag in tags_src:
            preserved[tag] = tags_src[tag]
        elif tag in edge:
            preserved[tag] = edge[tag]
        else:
            preserved[tag] = None
    return preserved


def _read_json_file(path: Path) -> dict[str, Any]:
    """Read plain .json or gzip-compressed .json.gz transparently (stdlib only)."""
    if path.suffix == ".gz" or path.name.endswith(".json.gz"):
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            return json.load(fh)
    return json.loads(path.read_text(encoding="utf-8"))


def load_snapshot(snapshot_path: Path, facilities_override_path: Path | None = None) -> LoadedSnapshot:
    if not snapshot_path.exists():
        raise FileNotFoundError(f"Graph snapshot not found at {snapshot_path}")

    raw = _read_json_file(snapshot_path)

    graph = nx.MultiDiGraph()
    for node in raw["nodes"]:
        graph.add_node(
            str(node["id"]),
            lat=float(node["lat"]),
            lon=float(node["lon"]),
            label=node.get("label", str(node["id"])),
        )

    edge_lookup: dict[str, dict[str, Any]] = {}
    for edge in raw["edges"]:
        u = str(edge["u"])
        v = str(edge["v"])
        key = int(edge.get("key", 0))
        osm_tags = _extract_osm_tags(edge)
        attrs = {
            "edge_id": str(edge["edge_id"]),
            "name": edge.get("name", str(edge["edge_id"])),
            "length_m": float(edge["length_m"]),
            "travel_min": float(edge["travel_min"]),
            "mode": edge.get("mode", "drive"),
            "access": list(edge.get("access", ["drive"])),
            "is_closed": bool(edge.get("is_closed", False)),
            "geometry": edge.get("geometry"),
            "highway": osm_tags["highway"],
            "oneway": osm_tags["oneway"],
            "maxspeed_kmh": edge.get("maxspeed_kmh"),
            "osm_tags": osm_tags,
            "u": u,
            "v": v,
            "edge_key": key,
        }
        graph.add_edge(u, v, key=key, **attrs)
        edge_lookup[attrs["edge_id"]] = attrs

    def parse_evidence(ev_block: dict[str, dict[str, Any]]) -> dict[str, dict[str, FactorEvidence]]:
        parsed: dict[str, dict[str, FactorEvidence]] = {}
        for edge_id, factors in ev_block.items():
            parsed[edge_id] = {}
            for factor_name, item in factors.items():
                parsed[edge_id][factor_name] = FactorEvidence(
                    factor=factor_name,
                    value=None if item.get("value") is None else float(item["value"]),
                    quality=float(item.get("quality", 0.0)),
                    is_expired=bool(item.get("is_expired", False)),
                    is_synthetic=bool(item.get("is_synthetic", True)),
                    observed_at=item.get("observed_at"),
                    expires_at=item.get("expires_at"),
                    source_id=item.get("source_id"),
                )
        return parsed

    evidence_by_edge = parse_evidence(raw.get("evidence", {}))
    limited_raw = raw.get("limited_evidence", {})
    if limited_raw:
        limited_evidence_by_edge = parse_evidence(limited_raw)
    else:
        # Derive a deterministic degraded scenario by stripping lighting and accident history.
        limited_evidence_by_edge = {
            edge_id: {
                k: v for k, v in fmap.items() if k not in ("lighting", "accident_history")
            }
            for edge_id, fmap in evidence_by_edge.items()
        }

    facilities = list(raw.get("facilities", []))
    sources = list(raw.get("sources", []))

    # Automatically load real OSM facilities (.json or .json.gz) when present.
    if facilities_override_path is not None and facilities_override_path.exists():
        try:
            fac_raw = _read_json_file(facilities_override_path)
            real_facs = fac_raw.get("facilities", [])
            if isinstance(real_facs, list) and len(real_facs) > 0:
                facilities = real_facs
                src_meta = fac_raw.get("source")
                if isinstance(src_meta, dict) and not any(s.get("id") == src_meta.get("id") for s in sources):
                    sources.append(src_meta)
        except Exception:
            pass

    return LoadedSnapshot(
        snapshot_meta=raw["snapshot"],
        pilot_area=raw.get("pilot_area", "Chhatrapati Sambhajinagar (Demo Pilot Area)"),
        bounds=raw.get("bounds", {}),
        graph=graph,
        evidence_by_edge=evidence_by_edge,
        limited_evidence_by_edge=limited_evidence_by_edge,
        sources=sources,
        facilities=facilities,
        landmarks=list(raw.get("landmarks", [])),
        limitations=list(raw.get("limitations", [])),
        edge_lookup=edge_lookup,
    )
