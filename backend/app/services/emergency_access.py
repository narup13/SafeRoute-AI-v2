"""Road-network Emergency Accessibility Module (SafeRoute AI v2.0 Phase 6).

Computes legal, directed road-network distance and estimated travel time from candidate
routes to mapped hospitals, police stations, and verified assistance locations.

Honesty & Safety Rules:
  - Uses multi-source Dijkstra on the directed MultiDiGraph respecting `is_edge_accessible()`
    (one-way roads, closures, legal access, and travel mode).
  - Strictly distinguishes VERIFIED facilities from UNVERIFIED map records.
  - NEVER claims a facility is open, staffed, or capable of providing emergency assistance
    unless reliable evidence explicitly supports that claim (`open_status_verified = False`).
  - NEVER implies guaranteed emergency response.
"""

from __future__ import annotations

import hashlib
import heapq
import itertools
import time
from dataclasses import dataclass
from typing import Any

import networkx as nx

from app.risk.mobility_profiles import get_mobility_profile
from app.routing.engine import get_prepared_graph, haversine_m, snap_to_nearest_node
from app.routing.risk_router import is_edge_accessible

VALID_CATEGORIES = ("hospital", "police", "assistance")


def classify_facility_verification(item: dict[str, Any]) -> tuple[bool, str]:
    """Return (is_verified, verification_status) strictly from provenance metadata."""
    src = str(item.get("source_id", "")).lower()
    if item.get("is_verified") is True and "demo" not in src and "synthetic" not in src:
        return (True, "verified")
    if item.get("verification_status") == "verified" and "demo" not in src and "synthetic" not in src:
        return (True, "verified")
    return (False, "unverified")


def assess_route_emergency_access(
    graph: nx.MultiDiGraph,
    facilities: list[dict[str, Any]],
    route_nodes: list[str],
    *,
    mode: str = "drive",
    max_snap_distance_m: float = 1200.0,
    max_results_per_category: int = 3,
    is_synthetic_snapshot: bool = False,
) -> dict[str, Any]:
    """Run multi-source directed Dijkstra from route nodes to all mapped facilities."""
    limitations: list[str] = [
        "Open, staffed, and emergency-capability status are NOT verified for unverified map records.",
        "Estimated road travel times ignore live traffic jams and signal delays and do NOT guarantee emergency response.",
    ]
    emergency_notice = "In an emergency, call local emergency services (112)."

    if is_synthetic_snapshot:
        limitations.append("Active snapshot contains synthetic/demo reference locations.")

    if not facilities:
        limitations.append(
            "No hospitals, police stations, or assistance locations are loaded in the active snapshot."
        )
        return {
            "mode": mode,
            "accessibility_tier": "no_facilities_mapped",
            "reachable_count": 0,
            "unreachable_count": 0,
            "verified_count": 0,
            "unverified_count": 0,
            "nearest_hospital": None,
            "nearest_police": None,
            "nearest_assistance": None,
            "facilities": [],
            "guaranteed_response": False,
            "limitations": limitations,
            "emergency_notice": emergency_notice,
        }

    prep = get_prepared_graph(graph)
    profile = get_mobility_profile(mode)
    graph_is_walk = any(
        d.get("mode") == "walk"
        for _, _, d in itertools.islice(graph.edges(data=True), 5)
    )
    time_mult = 1.0 if (mode == "walk" and graph_is_walk) else profile.speed_multiplier_on_drive_graph

    valid_sources = [str(n) for n in route_nodes if str(n) in prep.coords]
    if not valid_sources:
        limitations.append("No route nodes matched the road graph for accessibility calculation.")
        return {
            "mode": mode,
            "accessibility_tier": "unavailable",
            "reachable_count": 0,
            "unreachable_count": len(facilities),
            "verified_count": 0,
            "unverified_count": len(facilities),
            "nearest_hospital": None,
            "nearest_police": None,
            "nearest_assistance": None,
            "facilities": [],
            "guaranteed_response": False,
            "limitations": limitations,
            "emergency_notice": emergency_notice,
        }

    # Multi-source forward Dijkstra from all nodes along the candidate route
    # Priority queue entries: (travel_min, dist_m, node_id)
    best_time: dict[str, float] = {}
    best_dist: dict[str, float] = {}
    pq: list[tuple[float, float, str]] = []
    for src in dict.fromkeys(valid_sources):
        best_time[src] = 0.0
        best_dist[src] = 0.0
        heapq.heappush(pq, (0.0, 0.0, src))

    visited: set[str] = set()
    while pq:
        t_u, d_u, u = heapq.heappop(pq)
        if u in visited:
            continue
        visited.add(u)
        for v, edge_list in prep.forward.get(u, {}).items():
            if v in visited:
                continue
            # Pick minimum accessible travel_min parallel edge
            best_te = float("inf")
            best_len = 0.0
            for _k, data in edge_list:
                if not is_edge_accessible(data, mode):
                    continue
                te = max(0.0, float(data["travel_min"]) * time_mult)
                if te < best_te:
                    best_te = te
                    best_len = max(0.0, float(data["length_m"]))
            if best_te == float("inf"):
                continue
            nt = t_u + best_te
            if nt < best_time.get(v, float("inf")):
                best_time[v] = nt
                best_dist[v] = d_u + best_len
                heapq.heappush(pq, (nt, d_u + best_len, v))

    # Map each facility to its nearest road node and read exact directed road-network cost
    assessed: list[dict[str, Any]] = []
    verified_count = 0
    unverified_count = 0
    reachable_count = 0
    unreachable_count = 0

    for item in facilities:
        f_lat = float(item["lat"])
        f_lon = float(item["lon"])
        category = str(item.get("category", "assistance")).lower()
        if category not in VALID_CATEGORIES:
            category = "assistance"

        is_ver, ver_status = classify_facility_verification(item)
        if is_ver:
            verified_count += 1
        else:
            unverified_count += 1

        open_verified = bool(item.get("operational_status_evidence") and is_ver)
        snap = snap_to_nearest_node(graph, f_lat, f_lon, max_distance_m=max_snap_distance_m)

        # Straight-line lower-bound distance to nearest route node (reference only)
        sl_m = min(
            haversine_m(f_lat, f_lon, prep.coords[n][0], prep.coords[n][1])
            for n in valid_sources
        )

        if snap is not None and snap[0] in best_time:
            fn, snap_m = snap
            road_m = best_dist[fn] + snap_m
            # Approximate snap walk/drive connector at 20 km/h (drive) or 4.5 km/h (walk)
            snap_speed = 75.0 if mode == "walk" else 333.0
            road_min = best_time[fn] + (snap_m / snap_speed)
            reachable = True
            reachable_count += 1
        else:
            road_m = None
            road_min = None
            reachable = False
            unreachable_count += 1

        assessed.append(
            {
                "id": str(item["id"]),
                "name": str(item.get("name", item["id"])),
                "category": category,
                "location": {"lat": f_lat, "lon": f_lon},
                "source_id": str(item.get("source_id", "unknown")),
                "observed_at": str(item.get("observed_at", "")),
                "verification_status": ver_status,
                "is_verified": is_ver,
                "operational_status": "verified_open" if open_verified else "unverified",
                "open_status_verified": open_verified,
                "reachable": reachable,
                "road_distance_km": None if road_m is None else round(road_m / 1000.0, 2),
                "estimated_travel_min": None if road_min is None else round(road_min, 1),
                "straight_line_km": round(sl_m / 1000.0, 2),
                "address_hint": str(item.get("address_hint", "")),
                "guaranteed_response": False,
            }
        )

    def _sort_key(x: dict[str, Any]) -> tuple[int, float]:
        if not x["reachable"] or x["estimated_travel_min"] is None:
            return (1, float("inf"))
        return (0, float(x["estimated_travel_min"]))

    assessed.sort(key=_sort_key)

    hospitals = [f for f in assessed if f["category"] == "hospital" and f["reachable"]]
    police = [f for f in assessed if f["category"] == "police" and f["reachable"]]
    assistance = [f for f in assessed if f["category"] == "assistance" and f["reachable"]]

    nearest_h = hospitals[0] if hospitals else None
    nearest_p = police[0] if police else None
    nearest_a = assistance[0] if assistance else None

    if reachable_count == 0:
        tier = "limited"
    else:
        best_any = min(
            [f["estimated_travel_min"] for f in (nearest_h, nearest_p, nearest_a) if f is not None]
        )
        if best_any <= 6.0:
            tier = "high"
        elif best_any <= 15.0:
            tier = "moderate"
        else:
            tier = "limited"

    selected = (
        hospitals[:max_results_per_category]
        + police[:max_results_per_category]
        + assistance[:max_results_per_category]
    )
    if not selected:
        selected = assessed[:6]

    return {
        "mode": mode,
        "accessibility_tier": tier,
        "reachable_count": reachable_count,
        "unreachable_count": unreachable_count,
        "verified_count": verified_count,
        "unverified_count": unverified_count,
        "nearest_hospital": nearest_h,
        "nearest_police": nearest_p,
        "nearest_assistance": nearest_a,
        "facilities": selected,
        "guaranteed_response": False,
        "limitations": limitations,
        "emergency_notice": emergency_notice,
    }


@dataclass
class _CacheEntry:
    stored_mono: float
    payload: dict[str, Any]


class EmergencyAccessibilityService:
    """TTL-cached wrapper around road-network emergency accessibility evaluation."""

    def __init__(self, ttl_sec: int = 600) -> None:
        self.ttl_sec = max(30, int(ttl_sec))
        self._cache: dict[str, _CacheEntry] = {}

    def _key(self, snapshot_id: str, mode: str, route_nodes: list[str], fac_count: int) -> str:
        digest = hashlib.sha256(",".join(route_nodes).encode("utf-8")).hexdigest()[:16]
        return f"{snapshot_id}:{mode}:{fac_count}:{digest}"

    def assess(
        self,
        *,
        snapshot_id: str,
        graph: nx.MultiDiGraph,
        facilities: list[dict[str, Any]],
        route_nodes: list[str],
        mode: str = "drive",
        max_snap_distance_m: float = 1200.0,
        is_synthetic_snapshot: bool = False,
    ) -> dict[str, Any]:
        key = self._key(snapshot_id, mode, route_nodes, len(facilities))
        now = time.monotonic()
        entry = self._cache.get(key)
        if entry is not None and (now - entry.stored_mono) < self.ttl_sec:
            return {**entry.payload, "cache_hit": True}

        result = assess_route_emergency_access(
            graph,
            facilities,
            route_nodes,
            mode=mode,
            max_snap_distance_m=max_snap_distance_m,
            is_synthetic_snapshot=is_synthetic_snapshot,
        )
        if len(self._cache) >= 256:
            self._cache.clear()
        self._cache[key] = _CacheEntry(stored_mono=now, payload=result)
        return {**result, "cache_hit": False}
