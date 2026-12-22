"""Road-segment-level risk-aware graph routing engine (SafeRoute AI v2.0 Phase 2).

Uses the existing NetworkX MultiDiGraph + PreparedGraph spatial/adjacency structures
and runs optimal bidirectional A* (with provably admissible heuristics) plus a
reference Dijkstra helper for deterministic verification.

Edge cost formulation (strictly nonnegative for alpha >= 0, beta >= 0):
    cost_e = t_e * (1 + alpha * r_e + beta * u_e)

where:
    t_e > 0        mode-adjusted travel time (minutes)
    r_e in [0, 1]  estimated hazard risk (missing/stale uses neutral prior 0.5, NEVER 0.0)
    u_e in [0, 1]  evidence uncertainty (1.0 - evidence_confidence_score / 100.0)
    alpha >= 0     risk penalty weight
    beta >= 0      uncertainty penalty weight

Because alpha, beta, r_e, u_e >= 0, cost_e >= t_e on every edge, so
h(n) = haversine_m(n, target) / max_speed_m_per_min is strictly admissible.

NOTE: All risk scores and exposure deltas are deterministic heuristic proxies —
NEVER validated probabilities or claims of real-world accident reduction.
"""

from __future__ import annotations

import heapq
import itertools
import math
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Literal

import networkx as nx

from app.risk.carre import FACTOR_LABELS, FactorEvidence
from app.risk.evidence_engine import (
    EdgeEvidenceAssessment,
    EvidenceEngineConfig,
    EvidenceObservation,
    EvidenceType,
    RouteEvidenceSummary,
    evaluate_edge_evidence,
    evaluate_route_evidence,
)
from app.risk.mobility_profiles import MobilityProfile, get_mobility_profile
from app.routing.engine import (
    EdgeKeyTuple,
    MAX_HEURISTIC_SPEED_M_PER_MIN,
    PreparedGraph,
    build_geojson_coordinates,
    get_prepared_graph,
    haversine_m,
)

RouteKindV2 = Literal["shortest_distance", "fastest", "balanced", "lower_estimated_risk"]

RESTRICTED_OSM_ACCESS = frozenset({"no", "private", "military", "forbidden", "restricted"})
WALK_FORBIDDEN_HIGHWAYS = frozenset({"motorway", "motorway_link"})
DRIVE_FORBIDDEN_HIGHWAYS = frozenset({"footway", "pedestrian", "steps", "bridleway", "cycleway"})
TWO_WHEELER_FORBIDDEN_HIGHWAYS = frozenset({"footway", "pedestrian", "steps", "bridleway"})

# Conservative admissible upper bounds for heuristic optimality
MAX_WALK_HEURISTIC_M_PER_MIN = 8.0 * 1000.0 / 60.0  # 8 km/h


@dataclass(frozen=True)
class RiskCostConfig:
    """Configurable nonnegative weights and detour constraints."""

    alpha_balanced: float = 1.5
    beta_balanced: float = 0.4
    alpha_lower_risk: float = 4.5
    beta_lower_risk: float = 0.8
    detour_cap_time: float = 0.25  # max +25% travel time over fastest
    detour_cap_distance: float = 0.40  # max +40% distance over shortest distance

    def __post_init__(self) -> None:
        for name in (
            "alpha_balanced",
            "beta_balanced",
            "alpha_lower_risk",
            "beta_lower_risk",
            "detour_cap_time",
            "detour_cap_distance",
        ):
            val = float(getattr(self, name))
            if not math.isfinite(val) or val < 0.0:
                raise ValueError(f"{name} must be a finite nonnegative number (got {val!r}).")


@dataclass(frozen=True)
class SegmentRiskCost:
    edge_id: str
    name: str
    length_m: float
    travel_min: float
    risk: float  # r_e in [0, 1]
    uncertainty: float  # u_e in [0, 1]
    evidence_confidence_score: float  # [0, 100]
    evidence_status: str
    missing_factors: tuple[str, ...]
    stale_factors: tuple[str, ...]
    conflict_factors: tuple[str, ...]


@dataclass(frozen=True)
class RiskRouteCandidate:
    kind: RouteKindV2
    label: str
    algorithm: str
    nodes: tuple[str, ...]
    edge_keys: tuple[EdgeKeyTuple, ...]
    coordinates: list[list[float]]
    travel_min: float
    distance_km: float
    exposure_risk_min: float
    uncertainty_exposure_min: float
    weighted_cost: float
    eligible_within_cap: bool
    overhead_time_min: float
    overhead_time_pct: float
    overhead_dist_km: float
    overhead_dist_pct: float
    evidence_summary: RouteEvidenceSummary
    segments: tuple[SegmentRiskCost, ...]
    alpha_used: float
    beta_used: float


@dataclass(frozen=True)
class BaselineComparison:
    candidate_kind: RouteKindV2
    baseline_kind: Literal["fastest", "shortest_distance"]
    time_delta_min: float
    time_delta_pct: float
    distance_delta_km: float
    distance_delta_pct: float
    exposure_delta_risk_min: float
    exposure_delta_pct: float
    confidence_delta: float
    unknown_distance_share_delta: float
    note: str


@dataclass(frozen=True)
class RiskAwarePlanResult:
    routes: dict[RouteKindV2, RiskRouteCandidate]
    recommended_alternative: RouteKindV2 | None
    baseline_comparisons: tuple[BaselineComparison, ...]
    cost_config: RiskCostConfig
    warnings: tuple[str, ...]
    algorithm: str
    mode_profile: MobilityProfile | None = None


def is_edge_accessible(data: dict, mode: str) -> bool:
    """Enforce closures, explicit legal access restrictions, and transportation mode rules."""
    if data.get("is_closed", False):
        return False

    osm_tags = data.get("osm_tags") or {}
    raw_access_tag = osm_tags.get("access")
    if isinstance(raw_access_tag, str) and raw_access_tag.strip().lower() in RESTRICTED_OSM_ACCESS:
        return False
    if isinstance(raw_access_tag, list) and any(
        isinstance(a, str) and a.strip().lower() in RESTRICTED_OSM_ACCESS for a in raw_access_tag
    ):
        return False

    # Mode-specific highway legality checks from configurable MobilityProfile
    profile = get_mobility_profile(mode)
    hw_raw = osm_tags.get("highway") or data.get("highway")
    highways = (
        {h.strip().lower() for h in hw_raw if isinstance(h, str)}
        if isinstance(hw_raw, list)
        else ({hw_raw.strip().lower()} if isinstance(hw_raw, str) else set())
    )
    if highways & profile.forbidden_highways:
        # Motor vehicles may enter only when OSM explicitly sets motor_vehicle=yes
        if (
            highways & profile.requires_motor_vehicle_override_for
            and str(osm_tags.get("motor_vehicle", "")).lower() == "yes"
        ):
            pass
        else:
            return False

    # Snapshot-level access list (preserved from v1.0)
    allowed_modes = data.get("access", ["drive"])
    if isinstance(allowed_modes, str):
        allowed_modes = [allowed_modes]
    if mode in allowed_modes:
        return True
    if mode in ("two_wheeler", "walk") and "drive" in allowed_modes:
        return True
    return False


def compute_nonnegative_edge_cost(
    travel_min: float,
    risk: float,
    uncertainty: float,
    *,
    alpha: float,
    beta: float,
) -> float:
    """Compute strictly nonnegative composite edge cost."""
    t = max(0.0, float(travel_min))
    r = max(0.0, min(1.0, float(risk)))
    u = max(0.0, min(1.0, float(uncertainty)))
    if not math.isfinite(alpha) or alpha < 0.0:
        raise ValueError(f"alpha must be finite and >= 0 (got {alpha!r}).")
    if not math.isfinite(beta) or beta < 0.0:
        raise ValueError(f"beta must be finite and >= 0 (got {beta!r}).")
    return t * (1.0 + alpha * r + beta * u)


def _infer_evidence_type(ev: FactorEvidence) -> EvidenceType:
    if ev.is_synthetic:
        return "synthetic_fixture"
    src = (ev.source_id or "").lower()
    if "open-meteo" in src or "weather" in src:
        return "regional_weather"
    if "verified-community" in src or "audit" in src:
        return "moderator_verified_audit"
    if "official" in src or "morth" in src or "police" in src:
        return "official_verified"
    if "community" in src:
        return "community_unverified"
    return "osm_tag"


def _observations_from_carre_map(fmap: dict[str, FactorEvidence]) -> list[EvidenceObservation]:
    obs: list[EvidenceObservation] = []
    for factor, ev in fmap.items():
        # Strictly leave missing values unobserved (never substitute 0.0 risk).
        if ev.value is None:
            continue
        val = max(0.0, min(1.0, float(ev.value)))
        obs.append(
            EvidenceObservation(
                factor=factor,
                value=val,
                source_id=ev.source_id or f"unknown:{factor}",
                evidence_type=_infer_evidence_type(ev),
                observed_at=ev.observed_at,
                expires_at=ev.expires_at,
                is_synthetic=bool(ev.is_synthetic),
                is_expired=bool(ev.is_expired),
            )
        )
    return obs


def _best_accessible_edge(
    edge_list: list[tuple[int, dict]],
    weight_fn: Callable[[dict, int], float],
    mode: str,
) -> tuple[int, float] | None:
    best_k: int | None = None
    best_w = float("inf")
    for key, data in edge_list:
        if not is_edge_accessible(data, mode):
            continue
        w = weight_fn(data, key)
        if not math.isfinite(w) or w < 0.0:
            continue
        if w < best_w:
            best_w = w
            best_k = key
    if best_k is None:
        return None
    return (best_k, best_w)


def dijkstra_shortest_path(
    prep: PreparedGraph,
    source: str,
    target: str,
    weight_fn: Callable[[dict, int], float],
    mode: str,
) -> tuple[tuple[str, ...], tuple[EdgeKeyTuple, ...], float] | None:
    """Standard single-source Dijkstra (exact reference for nonnegative weights)."""
    if source == target or source not in prep.coords or target not in prep.coords:
        return None
    dist: dict[str, float] = {source: 0.0}
    parent: dict[str, tuple[str, int]] = {}
    pq: list[tuple[float, str]] = [(0.0, source)]
    visited: set[str] = set()

    while pq:
        d_u, u = heapq.heappop(pq)
        if u in visited:
            continue
        visited.add(u)
        if u == target:
            nodes = [target]
            edges: list[EdgeKeyTuple] = []
            cur = target
            while cur != source:
                pu, ek = parent[cur]
                edges.append((pu, cur, ek))
                nodes.append(pu)
                cur = pu
            nodes.reverse()
            edges.reverse()
            return (tuple(nodes), tuple(edges), d_u)

        for v, edge_list in prep.forward.get(u, {}).items():
            if v in visited:
                continue
            best_e = _best_accessible_edge(edge_list, weight_fn, mode)
            if best_e is None:
                continue
            ek, ew = best_e
            nd = d_u + ew
            if nd < dist.get(v, float("inf")):
                dist[v] = nd
                parent[v] = (u, ek)
                heapq.heappush(pq, (nd, v))
    return None


def bidirectional_astar_search(
    prep: PreparedGraph,
    source: str,
    target: str,
    weight_fn: Callable[[dict, int], float],
    mode: str,
    *,
    heuristic_mode: Literal["time", "distance"] = "time",
    time_mult: float = 1.0,
) -> tuple[tuple[str, ...], tuple[EdgeKeyTuple, ...], float] | None:
    """Optimal bidirectional A* over directed MultiDiGraph respecting access & one-way edges."""
    if source == target or source not in prep.coords or target not in prep.coords:
        return None

    t_lat, t_lon = prep.coords[target]
    s_lat, s_lon = prep.coords[source]

    if heuristic_mode == "distance":
        # Admissible lower bound for edge length_m is great-circle distance in meters.
        def h_fwd(nid: str) -> float:
            lat, lon = prep.coords[nid]
            return haversine_m(lat, lon, t_lat, t_lon)

        def h_bwd(nid: str) -> float:
            lat, lon = prep.coords[nid]
            return haversine_m(lat, lon, s_lat, s_lon)
    else:
        heur_speed = (
            MAX_WALK_HEURISTIC_M_PER_MIN
            if (mode == "walk" and time_mult == 1.0)
            else MAX_HEURISTIC_SPEED_M_PER_MIN
        )

        def h_fwd(nid: str) -> float:
            lat, lon = prep.coords[nid]
            return haversine_m(lat, lon, t_lat, t_lon) / heur_speed

        def h_bwd(nid: str) -> float:
            lat, lon = prep.coords[nid]
            return haversine_m(lat, lon, s_lat, s_lon) / heur_speed

    g_f: dict[str, float] = {source: 0.0}
    g_b: dict[str, float] = {target: 0.0}
    parent_f: dict[str, tuple[str, int]] = {}
    parent_b: dict[str, tuple[str, int]] = {}
    closed_f: set[str] = set()
    closed_b: set[str] = set()

    pq_f: list[tuple[float, float, str]] = [(h_fwd(source), 0.0, source)]
    pq_b: list[tuple[float, float, str]] = [(h_bwd(target), 0.0, target)]

    best_total = float("inf")
    meeting: str | None = None

    while pq_f and pq_b:
        if pq_f[0][0] >= best_total and pq_b[0][0] >= best_total:
            break

        if pq_f[0][0] <= pq_b[0][0]:
            _f, dist_u, u = heapq.heappop(pq_f)
            if u in closed_f:
                continue
            closed_f.add(u)
            if u in g_b and dist_u + g_b[u] < best_total:
                best_total = dist_u + g_b[u]
                meeting = u
            if dist_u > best_total:
                continue
            for v, edge_list in prep.forward.get(u, {}).items():
                if v in closed_f:
                    continue
                best_e = _best_accessible_edge(edge_list, weight_fn, mode)
                if best_e is None:
                    continue
                ek, ew = best_e
                nd = dist_u + ew
                if nd < g_f.get(v, float("inf")):
                    g_f[v] = nd
                    parent_f[v] = (u, ek)
                    heapq.heappush(pq_f, (nd + h_fwd(v), nd, v))
                    if v in g_b and nd + g_b[v] < best_total:
                        best_total = nd + g_b[v]
                        meeting = v
        else:
            _f, dist_v, v = heapq.heappop(pq_b)
            if v in closed_b:
                continue
            closed_b.add(v)
            if v in g_f and dist_v + g_f[v] < best_total:
                best_total = dist_v + g_f[v]
                meeting = v
            if dist_v > best_total:
                continue
            for u, edge_list in prep.reverse.get(v, {}).items():
                if u in closed_b:
                    continue
                best_e = _best_accessible_edge(edge_list, weight_fn, mode)
                if best_e is None:
                    continue
                ek, ew = best_e
                nd = dist_v + ew
                if nd < g_b.get(u, float("inf")):
                    g_b[u] = nd
                    parent_b[u] = (v, ek)
                    heapq.heappush(pq_b, (nd + h_bwd(u), nd, u))
                    if u in g_f and nd + g_f[u] < best_total:
                        best_total = nd + g_f[u]
                        meeting = u

    if meeting is None or not math.isfinite(best_total):
        return None

    left_nodes = [meeting]
    left_edges: list[EdgeKeyTuple] = []
    cur = meeting
    while cur != source:
        prev_u, ek = parent_f[cur]
        left_edges.append((prev_u, cur, ek))
        left_nodes.append(prev_u)
        cur = prev_u
    left_nodes.reverse()
    left_edges.reverse()

    right_nodes: list[str] = []
    right_edges: list[EdgeKeyTuple] = []
    cur = meeting
    while cur != target:
        next_v, ek = parent_b[cur]
        right_edges.append((cur, next_v, ek))
        right_nodes.append(next_v)
        cur = next_v

    return (tuple(left_nodes + right_nodes), tuple(left_edges + right_edges), best_total)


def _compare_pair(
    cand: RiskRouteCandidate,
    base: RiskRouteCandidate,
) -> BaselineComparison:
    t_delta = cand.travel_min - base.travel_min
    t_pct = (t_delta / base.travel_min * 100.0) if base.travel_min > 0 else 0.0
    d_delta = cand.distance_km - base.distance_km
    d_pct = (d_delta / base.distance_km * 100.0) if base.distance_km > 0 else 0.0
    e_delta = cand.exposure_risk_min - base.exposure_risk_min
    e_pct = (e_delta / base.exposure_risk_min * 100.0) if base.exposure_risk_min > 0 else 0.0
    c_delta = cand.evidence_summary.evidence_confidence_score - base.evidence_summary.evidence_confidence_score
    u_delta = cand.evidence_summary.unknown_distance_share - base.evidence_summary.unknown_distance_share

    if cand.edge_keys == base.edge_keys:
        note = f"Identical path to {base.kind.replace('_', ' ')} baseline."
    else:
        note = (
            f"Modeled heuristic delta vs {base.kind.replace('_', ' ')}: "
            f"{t_delta:+.2f} min ({t_pct:+.1f}%), "
            f"{d_delta:+.2f} km ({d_pct:+.1f}%), "
            f"{e_delta:+.2f} risk-min ({e_pct:+.1f}% modeled exposure — not a crash-reduction guarantee)."
        )

    return BaselineComparison(
        candidate_kind=cand.kind,
        baseline_kind=base.kind,  # type: ignore[arg-type]
        time_delta_min=round(t_delta, 2),
        time_delta_pct=round(t_pct, 1),
        distance_delta_km=round(d_delta, 3),
        distance_delta_pct=round(d_pct, 1),
        exposure_delta_risk_min=round(e_delta, 2),
        exposure_delta_pct=round(e_pct, 1),
        confidence_delta=round(c_delta, 1),
        unknown_distance_share_delta=round(u_delta, 3),
        note=note,
    )


def plan_risk_aware_routes(
    graph: nx.MultiDiGraph,
    evidence_by_edge: dict[str, dict[str, FactorEvidence]],
    origin_node: str,
    destination_node: str,
    *,
    mode: str = "drive",
    nighttime: bool = False,
    cost_config: RiskCostConfig | None = None,
    evidence_config: EvidenceEngineConfig | None = None,
    profile: MobilityProfile | None = None,
    reference_time: datetime | None = None,
    use_dijkstra: bool = False,
) -> RiskAwarePlanResult | None:
    """Compute shortest-distance, fastest, balanced, and lower-estimated-risk routes.

    Optimizes directly on directed road-segment edges with nonnegative composite costs.
    Never treats missing evidence as zero risk. Returns None if no accessible path exists.
    """
    if origin_node == destination_node:
        return None

    active_profile = profile or get_mobility_profile(mode)
    cfg = cost_config or RiskCostConfig(
        alpha_balanced=active_profile.default_alpha_balanced,
        beta_balanced=active_profile.default_beta_balanced,
        alpha_lower_risk=active_profile.default_alpha_lower_risk,
        beta_lower_risk=active_profile.default_beta_lower_risk,
    )
    ev_cfg = evidence_config or EvidenceEngineConfig(
        factor_weights=dict(active_profile.factor_weights),
        factor_multipliers=active_profile.factor_multipliers(nighttime=nighttime),
    )
    prep = get_prepared_graph(graph)

    graph_is_walk = any(
        d.get("mode") == "walk"
        for _, _, d in itertools.islice(graph.edges(data=True), 5)
    )
    time_mult = 1.0 if (mode == "walk" and graph_is_walk) else active_profile.speed_multiplier_on_drive_graph

    edge_assessment_cache: dict[str, EdgeEvidenceAssessment] = {}

    def get_edge_assessment(edge_id: str) -> EdgeEvidenceAssessment:
        cached = edge_assessment_cache.get(edge_id)
        if cached is not None:
            return cached
        obs = _observations_from_carre_map(evidence_by_edge.get(edge_id, {}))
        ea = evaluate_edge_evidence(
            edge_id,
            obs,
            config=ev_cfg,
            reference_time=reference_time,
            nighttime=nighttime,
        )
        edge_assessment_cache[edge_id] = ea
        return ea

    def run_search(
        weight_fn: Callable[[dict, int], float],
        heuristic_mode: Literal["time", "distance"],
    ) -> tuple[tuple[str, ...], tuple[EdgeKeyTuple, ...], float] | None:
        if use_dijkstra:
            return dijkstra_shortest_path(prep, origin_node, destination_node, weight_fn, mode)
        return bidirectional_astar_search(
            prep,
            origin_node,
            destination_node,
            weight_fn,
            mode,
            heuristic_mode=heuristic_mode,
            time_mult=time_mult,
        )

    algorithm_name = "dijkstra" if use_dijkstra else "bidirectional_astar_admissible"

    def materialize(
        raw: tuple[tuple[str, ...], tuple[EdgeKeyTuple, ...], float],
        *,
        kind: RouteKindV2,
        label: str,
        alpha_used: float,
        beta_used: float,
        fastest_min: float,
        shortest_km: float,
    ) -> RiskRouteCandidate:
        nodes, edge_keys, weighted_cost = raw
        total_time = 0.0
        total_dist_m = 0.0
        total_exp = 0.0
        total_unc_exp = 0.0
        route_ev_items: list[tuple[EdgeEvidenceAssessment, float, float]] = []
        segments: list[SegmentRiskCost] = []

        for u, v, k in edge_keys:
            data = graph[u][v][k]
            eid = str(data["edge_id"])
            t_e = max(0.0, float(data["travel_min"]) * time_mult)
            len_m = max(0.0, float(data["length_m"]))
            ea = get_edge_assessment(eid)
            # r_e = 1 - base_safety/100 (missing prior 0.5 stays 0.5, NEVER 0.0)
            r_e = max(0.0, min(1.0, 1.0 - ea.base_safety_score / 100.0))
            u_e = max(0.0, min(1.0, 1.0 - ea.evidence_confidence_score / 100.0))

            total_time += t_e
            total_dist_m += len_m
            total_exp += t_e * r_e
            total_unc_exp += t_e * u_e
            route_ev_items.append((ea, t_e, len_m))
            segments.append(
                SegmentRiskCost(
                    edge_id=eid,
                    name=str(data.get("name", eid)),
                    length_m=round(len_m, 1),
                    travel_min=round(t_e, 2),
                    risk=round(r_e, 3),
                    uncertainty=round(u_e, 3),
                    evidence_confidence_score=ea.evidence_confidence_score,
                    evidence_status=ea.evidence_status,
                    missing_factors=tuple(FACTOR_LABELS.get(f, f) for f in ea.missing_factors),
                    stale_factors=tuple(FACTOR_LABELS.get(f, f) for f in ea.stale_factors),
                    conflict_factors=tuple(FACTOR_LABELS.get(f, f) for f in ea.conflict_factors),
                )
            )

        summary = evaluate_route_evidence(route_ev_items, config=ev_cfg)
        dist_km = total_dist_m / 1000.0
        coords = build_geojson_coordinates(graph, edge_keys)

        ov_t = max(0.0, total_time - fastest_min) if fastest_min > 0 else 0.0
        ov_t_pct = (ov_t / fastest_min * 100.0) if fastest_min > 0 else 0.0
        ov_d = max(0.0, dist_km - shortest_km) if shortest_km > 0 else 0.0
        ov_d_pct = (ov_d / shortest_km * 100.0) if shortest_km > 0 else 0.0

        within_time_cap = fastest_min <= 0 or total_time <= fastest_min * (1.0 + cfg.detour_cap_time) + 1e-6
        within_dist_cap = shortest_km <= 0 or dist_km <= shortest_km * (1.0 + cfg.detour_cap_distance) + 1e-6

        return RiskRouteCandidate(
            kind=kind,
            label=label,
            algorithm=algorithm_name,
            nodes=nodes,
            edge_keys=edge_keys,
            coordinates=coords,
            travel_min=round(total_time, 2),
            distance_km=round(dist_km, 3),
            exposure_risk_min=round(total_exp, 2),
            uncertainty_exposure_min=round(total_unc_exp, 2),
            weighted_cost=round(weighted_cost, 3),
            eligible_within_cap=bool(within_time_cap and within_dist_cap),
            overhead_time_min=round(ov_t, 2),
            overhead_time_pct=round(ov_t_pct, 1),
            overhead_dist_km=round(ov_d, 3),
            overhead_dist_pct=round(ov_d_pct, 1),
            evidence_summary=summary,
            segments=tuple(segments),
            alpha_used=alpha_used,
            beta_used=beta_used,
        )

    # 1. Fastest baseline (pure travel time)
    fastest_raw = run_search(
        lambda data, _k: max(0.0, float(data["travel_min"]) * time_mult),
        heuristic_mode="time",
    )
    if fastest_raw is None:
        return None

    # 2. Shortest-distance baseline (pure length_m)
    shortest_raw = run_search(
        lambda data, _k: max(0.0, float(data["length_m"])),
        heuristic_mode="distance",
    )
    if shortest_raw is None:
        return None

    # Pre-measure baseline totals
    fastest_min = sum(max(0.0, float(graph[u][v][k]["travel_min"]) * time_mult) for u, v, k in fastest_raw[1])
    shortest_km = sum(max(0.0, float(graph[u][v][k]["length_m"])) for u, v, k in shortest_raw[1]) / 1000.0

    fastest = materialize(
        fastest_raw,
        kind="fastest",
        label="Fastest",
        alpha_used=0.0,
        beta_used=0.0,
        fastest_min=fastest_min,
        shortest_km=shortest_km,
    )
    shortest = materialize(
        shortest_raw,
        kind="shortest_distance",
        label="Shortest distance",
        alpha_used=0.0,
        beta_used=0.0,
        fastest_min=fastest_min,
        shortest_km=shortest_km,
    )

    def make_risk_weight(alpha: float, beta: float) -> Callable[[dict, int], float]:
        def _w(data: dict, _k: int) -> float:
            eid = str(data["edge_id"])
            t_e = max(0.0, float(data["travel_min"]) * time_mult)
            ea = get_edge_assessment(eid)
            r_e = max(0.0, min(1.0, 1.0 - ea.base_safety_score / 100.0))
            u_e = max(0.0, min(1.0, 1.0 - ea.evidence_confidence_score / 100.0))
            return compute_nonnegative_edge_cost(t_e, r_e, u_e, alpha=alpha, beta=beta)

        return _w

    # 3. Balanced risk-aware route (moderate risk & uncertainty penalties)
    bal_raw = run_search(make_risk_weight(cfg.alpha_balanced, cfg.beta_balanced), heuristic_mode="time")
    balanced = materialize(
        bal_raw or fastest_raw,
        kind="balanced",
        label="Balanced",
        alpha_used=cfg.alpha_balanced,
        beta_used=cfg.beta_balanced,
        fastest_min=fastest_min,
        shortest_km=shortest_km,
    )

    # 4. Lower-estimated-risk route (stronger risk & uncertainty penalties)
    low_raw = run_search(make_risk_weight(cfg.alpha_lower_risk, cfg.beta_lower_risk), heuristic_mode="time")
    lower_risk = materialize(
        low_raw or fastest_raw,
        kind="lower_estimated_risk",
        label="Lower estimated risk",
        alpha_used=cfg.alpha_lower_risk,
        beta_used=cfg.beta_lower_risk,
        fastest_min=fastest_min,
        shortest_km=shortest_km,
    )

    routes: dict[RouteKindV2, RiskRouteCandidate] = {
        "shortest_distance": shortest,
        "fastest": fastest,
        "balanced": balanced,
        "lower_estimated_risk": lower_risk,
    }

    warnings: list[str] = []

    # Check detour caps honestly — never silently serve an excessive detour as recommended.
    for kind_check in ("balanced", "lower_estimated_risk"):
        cand = routes[kind_check]
        if not cand.eligible_within_cap:
            warnings.append(
                f"{cand.label} path exceeds detour limit "
                f"(+{cand.overhead_time_pct:.0f}% time vs {cfg.detour_cap_time * 100:.0f}% cap, "
                f"+{cand.overhead_dist_pct:.0f}% distance vs {cfg.detour_cap_distance * 100:.0f}% cap)."
            )

    # Decide recommended alternative with strict evidence & detour gates
    recommended: RouteKindV2 | None = None
    if (
        lower_risk.eligible_within_cap
        and lower_risk.edge_keys != fastest.edge_keys
        and lower_risk.exposure_risk_min < fastest.exposure_risk_min - 1e-3
        and lower_risk.evidence_summary.evidence_status != "insufficient_evidence"
    ):
        recommended = "lower_estimated_risk"
    elif (
        balanced.eligible_within_cap
        and balanced.edge_keys != fastest.edge_keys
        and balanced.exposure_risk_min < fastest.exposure_risk_min - 1e-3
        and balanced.evidence_summary.evidence_status != "insufficient_evidence"
    ):
        recommended = "balanced"
    else:
        if fastest.evidence_summary.evidence_status == "insufficient_evidence":
            warnings.append(
                "Insufficient evidence along the corridor — missing observations use neutral prior 0.50 (not zero risk)."
            )
        elif (
            lower_risk.edge_keys == fastest.edge_keys
            and balanced.edge_keys == fastest.edge_keys
        ):
            warnings.append(
                "The fastest route already achieves the lowest modeled exposure among accessible options."
            )

    if any(r.evidence_summary.has_synthetic_data for r in routes.values()):
        warnings.append(
            "Synthetic demo snapshot: road-segment risk proxies are illustrative only."
        )

    comparisons = (
        _compare_pair(balanced, fastest),
        _compare_pair(balanced, shortest),
        _compare_pair(lower_risk, fastest),
        _compare_pair(lower_risk, shortest),
    )

    return RiskAwarePlanResult(
        routes=routes,
        recommended_alternative=recommended,
        baseline_comparisons=comparisons,
        cost_config=cfg,
        warnings=tuple(warnings),
        algorithm=algorithm_name,
        mode_profile=active_profile,
    )


def _route_factor_averages(
    edge_ids: list[str],
    evidence_by_edge: dict[str, dict[str, FactorEvidence]],
) -> dict[str, float | None]:
    """Compute raw observed average hazard [0, 1] per factor along a route (None if unobserved)."""
    sums: dict[str, float] = {}
    counts: dict[str, int] = {}
    for eid in edge_ids:
        fmap = evidence_by_edge.get(eid, {})
        for factor, ev in fmap.items():
            if ev.value is None or ev.is_expired:
                continue
            sums[factor] = sums.get(factor, 0.0) + max(0.0, min(1.0, float(ev.value)))
            counts[factor] = counts.get(factor, 0) + 1
    out: dict[str, float | None] = {}
    for f in ("accident_history", "road_surface", "lighting", "weather"):
        out[f] = round(sums[f] / counts[f], 3) if counts.get(f, 0) > 0 else None
    return out


def explain_mode_differences(
    plans_by_mode: dict[str, RiskAwarePlanResult | None],
    evidence_by_edge: dict[str, dict[str, FactorEvidence]],
) -> list[dict[str, Any]]:
    """Compare recommended (or lower_estimated_risk) routes across travel modes using actual risk factors."""
    explanations: list[dict[str, Any]] = []
    chosen_edges: dict[str, list[str]] = {}
    chosen_kind: dict[str, str] = {}
    factor_avgs: dict[str, dict[str, float | None]] = {}

    for m, plan in plans_by_mode.items():
        if plan is None:
            continue
        pref_kind = plan.recommended_alternative or "lower_estimated_risk"
        cand = plan.routes[pref_kind]
        chosen_kind[m] = pref_kind
        chosen_edges[m] = [s.edge_id for s in cand.segments]
        factor_avgs[m] = _route_factor_averages(chosen_edges[m], evidence_by_edge)

    mode_order = [m for m in ("drive", "two_wheeler", "walk") if m in plans_by_mode]
    for i, m in enumerate(mode_order):
        plan = plans_by_mode[m]
        profile = get_mobility_profile(m)
        if plan is None:
            explanations.append(
                {
                    "mode": m,
                    "label": profile.label,
                    "accessible": False,
                    "chosen_kind": None,
                    "edge_ids": [],
                    "differs_from": [],
                    "top_weighted_factor": profile.top_factor(),
                    "primary_reason": f"No accessible route for {profile.short_label} under legal road-access rules.",
                    "factor_averages": {},
                }
            )
            continue

        differs_from: list[str] = []
        driver_reasons: list[str] = []
        my_edges = chosen_edges[m]
        my_avgs = factor_avgs[m]

        for other in mode_order:
            if other == m or other not in chosen_edges:
                continue
            other_edges = chosen_edges[other]
            if my_edges != other_edges:
                other_prof = get_mobility_profile(other)
                differs_from.append(other)
                # Find the factor with largest (my_weight - other_weight) or largest hazard reduction
                best_factor = None
                best_score = -1.0
                other_avgs = factor_avgs[other]
                for f in ("accident_history", "road_surface", "lighting", "weather"):
                    v_my = my_avgs.get(f)
                    v_ot = other_avgs.get(f)
                    if v_my is None or v_ot is None:
                        continue
                    diff = v_ot - v_my  # positive means my route has LOWER observed hazard
                    weighted_gain = diff * profile.factor_weights[f]
                    if weighted_gain > best_score:
                        best_score = weighted_gain
                        best_factor = f
                if best_factor is not None and best_score > 0.01:
                    f_label = FACTOR_LABELS.get(best_factor, best_factor)
                    driver_reasons.append(
                        f"Differs from {other_prof.short_label}: lower {f_label.lower()} hazard "
                        f"({my_avgs[best_factor]:.2f} vs {other_avgs[best_factor]:.2f}, "
                        f"weight {profile.factor_weights[best_factor]:.2f})."
                    )
                else:
                    driver_reasons.append(
                        f"Differs from {other_prof.short_label} due to road-access rules or speed/risk balance."
                    )

        if not driver_reasons:
            top_f = profile.top_factor()
            driver_reasons.append(
                f"Same corridor as other accessible mode(s); top weighted factor is "
                f"{FACTOR_LABELS.get(top_f, top_f)} ({profile.factor_weights[top_f]:.2f})."
            )

        cand = plan.routes[chosen_kind[m]]
        explanations.append(
            {
                "mode": m,
                "label": profile.label,
                "accessible": True,
                "chosen_kind": chosen_kind[m],
                "travel_min": cand.travel_min,
                "distance_km": cand.distance_km,
                "exposure_risk_min": cand.exposure_risk_min,
                "evidence_confidence_score": cand.evidence_summary.evidence_confidence_score,
                "edge_ids": my_edges,
                "differs_from": differs_from,
                "top_weighted_factor": profile.top_factor(),
                "primary_reason": " ".join(driver_reasons),
                "factor_averages": my_avgs,
                "is_calibrated": profile.is_calibrated,
            }
        )

    return explanations
