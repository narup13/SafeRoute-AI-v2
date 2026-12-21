"""Directed MultiDiGraph routing engine with precomputed spatial index & bidirectional A*.

Phase 4 performance upgrades:
  1. SpatialNodeIndex: precomputed grid-bucket index (O(1) average nearest-node snapping)
     instead of linear O(N) scan over thousands of OSM intersections.
  2. PreparedGraph: pre-groups parallel edges once per snapshot so request-time searches
     never rebuild a full nx.DiGraph copy 9 times per query.
  3. Bidirectional A* with an admissible Haversine travel-time heuristic (guaranteed
     optimal on nonnegative edge costs).
"""

from __future__ import annotations

import heapq
import itertools
import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Callable

import networkx as nx

from app.risk.carre import (
    CANDIDATE_LAMBDAS,
    DEFAULT_MU,
    DEFAULT_PRIOR,
    MODE_TIME_MULTIPLIERS,
    EdgeMetrics,
    FactorEvidence,
    RouteEvaluation,
    compute_edge_metrics,
    evaluate_route,
    optimization_edge_cost,
)

EdgeKeyTuple = tuple[str, str, int]

# Upper-bound urban speed for admissible A* heuristic (km/h -> m/min).
# Keeping this generous (120 km/h) guarantees h(n) never overestimates actual travel_min.
MAX_HEURISTIC_SPEED_M_PER_MIN: float = 120.0 * 1000.0 / 60.0  # 2000 m/min


@dataclass(frozen=True)
class PathCandidate:
    nodes: tuple[str, ...]
    edge_keys: tuple[EdgeKeyTuple, ...]
    edge_metrics: tuple[EdgeMetrics, ...]
    evaluation: RouteEvaluation
    distance_km: float
    source_lambda: float


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2.0) ** 2
    )
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


class SpatialNodeIndex:
    """Fast uniform-grid spatial index for nearest road-node snapping (zero C dependencies).

    Cell size ~0.002 deg (~220 m at equator/India). Searches expanding rings around the query
    cell so nearest-node lookup stays sub-millisecond even on 25,000+ node city graphs.
    """

    def __init__(self, graph: nx.MultiDiGraph, cell_deg: float = 0.002) -> None:
        self.cell_deg = cell_deg
        self.coords: dict[str, tuple[float, float]] = {}
        self.buckets: dict[tuple[int, int], list[str]] = defaultdict(list)
        for node_id, data in graph.nodes(data=True):
            nid = str(node_id)
            lat = float(data["lat"])
            lon = float(data["lon"])
            self.coords[nid] = (lat, lon)
            self.buckets[self._cell(lat, lon)].append(nid)

    def _cell(self, lat: float, lon: float) -> tuple[int, int]:
        return (math.floor(lat / self.cell_deg), math.floor(lon / self.cell_deg))

    def nearest(self, lat: float, lon: float, max_distance_m: float = 1200.0) -> tuple[str, float] | None:
        if not self.coords:
            return None
        c_lat, c_lon = self._cell(lat, lon)
        # Max rings needed to cover max_distance_m (~111 km per degree)
        max_ring = max(1, int(math.ceil((max_distance_m / 111000.0) / self.cell_deg)) + 1)

        best_node: str | None = None
        best_dist = float("inf")

        for ring in range(max_ring + 1):
            found_any_in_ring = False
            for d_lat in range(-ring, ring + 1):
                for d_lon in range(-ring, ring + 1):
                    if ring > 0 and max(abs(d_lat), abs(d_lon)) != ring:
                        continue
                    bucket = self.buckets.get((c_lat + d_lat, c_lon + d_lon))
                    if not bucket:
                        continue
                    found_any_in_ring = True
                    for nid in bucket:
                        nlat, nlon = self.coords[nid]
                        d = haversine_m(lat, lon, nlat, nlon)
                        if d < best_dist:
                            best_dist = d
                            best_node = nid
            # Stop only once the outer ring boundary strictly exceeds best_dist (corner-safe at 19°N).
            ring_min_m = max(0, ring - 1) * self.cell_deg * 100000.0
            if best_node is not None and ring > 0 and ring_min_m > best_dist:
                break

        if best_node is None or best_dist > max_distance_m:
            return None
        return (best_node, best_dist)


class PreparedGraph:
    """Precomputed forward/reverse adjacency & spatial index cached per LoadedSnapshot."""

    def __init__(self, graph: nx.MultiDiGraph) -> None:
        self.spatial = SpatialNodeIndex(graph)
        # forward[u][v] = [(key, data), ...]
        self.forward: dict[str, dict[str, list[tuple[int, dict]]]] = defaultdict(lambda: defaultdict(list))
        # reverse[v][u] = [(key, data), ...]
        self.reverse: dict[str, dict[str, list[tuple[int, dict]]]] = defaultdict(lambda: defaultdict(list))
        self.coords: dict[str, tuple[float, float]] = self.spatial.coords

        for u, v, k, data in graph.edges(keys=True, data=True):
            if data.get("is_closed", False):
                continue
            su, sv, sk = str(u), str(v), int(k)
            self.forward[su][sv].append((sk, data))
            self.reverse[sv][su].append((sk, data))


# Cache PreparedGraph instances keyed by id(graph) + edge count to keep existing callers compatible.
_PREPARED_CACHE: dict[tuple[int, int, int], PreparedGraph] = {}


def invalidate_prepared_cache() -> None:
    """Clear cached PreparedGraph adjacency structures on snapshot hot-reload."""
    _PREPARED_CACHE.clear()


def get_prepared_graph(graph: nx.MultiDiGraph) -> PreparedGraph:
    cache_key = (id(graph), graph.number_of_nodes(), graph.number_of_edges())
    cached = _PREPARED_CACHE.get(cache_key)
    if cached is not None:
        return cached
    prep = PreparedGraph(graph)
    if len(_PREPARED_CACHE) >= 8:
        _PREPARED_CACHE.clear()
    _PREPARED_CACHE[cache_key] = prep
    return prep


def snap_to_nearest_node(
    graph: nx.MultiDiGraph,
    lat: float,
    lon: float,
    max_distance_m: float = 1200.0,
) -> tuple[str, float] | None:
    """Return (node_id, distance_m) using the precomputed spatial index."""
    return get_prepared_graph(graph).spatial.nearest(lat, lon, max_distance_m=max_distance_m)


def _best_edge_between(
    edge_list: list[tuple[int, dict]],
    weight_fn: Callable[[dict, int], float],
    mode: str,
) -> tuple[int, float] | None:
    best_k: int | None = None
    best_w = float("inf")
    for key, data in edge_list:
        allowed_modes = data.get("access", ["drive"])
        if mode not in allowed_modes and not (mode in ("two_wheeler", "walk") and "drive" in allowed_modes):
            continue
        w = weight_fn(data, key)
        if w < 0 or not math.isfinite(w):
            continue
        if w < best_w:
            best_w = w
            best_k = key
    if best_k is None:
        return None
    return (best_k, best_w)


def _bidirectional_astar(
    prep: PreparedGraph,
    source: str,
    target: str,
    weight_fn: Callable[[dict, int], float],
    mode: str,
    time_mult: float = 1.0,
) -> tuple[tuple[str, ...], tuple[EdgeKeyTuple, ...]] | None:
    """Optimal bidirectional A* over precomputed MultiDiGraph adjacency."""
    if source == target or source not in prep.coords or target not in prep.coords:
        return None

    t_lat, t_lon = prep.coords[target]
    s_lat, s_lon = prep.coords[source]
    # Admissible speed upper bound scaled for mode (walk is slower, so tighter admissible bound).
    heur_speed = (8.0 * 1000.0 / 60.0) if (mode == "walk" and time_mult == 1.0) else MAX_HEURISTIC_SPEED_M_PER_MIN

    def h_fwd(nid: str) -> float:
        lat, lon = prep.coords[nid]
        return haversine_m(lat, lon, t_lat, t_lon) / heur_speed

    def h_bwd(nid: str) -> float:
        lat, lon = prep.coords[nid]
        return haversine_m(lat, lon, s_lat, s_lon) / heur_speed

    g_f: dict[str, float] = {source: 0.0}
    g_b: dict[str, float] = {target: 0.0}
    parent_f: dict[str, tuple[str, int]] = {}  # node -> (prev_node, edge_key)
    parent_b: dict[str, tuple[str, int]] = {}  # node -> (next_node, edge_key)
    closed_f: set[str] = set()
    closed_b: set[str] = set()

    pq_f: list[tuple[float, float, str]] = [(h_fwd(source), 0.0, source)]
    pq_b: list[tuple[float, float, str]] = [(h_bwd(target), 0.0, target)]

    best_total = float("inf")
    meeting: str | None = None

    while pq_f and pq_b:
        # Early termination when combined min f-value cannot beat best known path
        if pq_f[0][0] >= best_total and pq_b[0][0] >= best_total:
            break

        expand_forward = pq_f[0][0] <= pq_b[0][0]
        if expand_forward:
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
                best_e = _best_edge_between(edge_list, weight_fn, mode)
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
                best_e = _best_edge_between(edge_list, weight_fn, mode)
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

    # Reconstruct source -> meeting
    left_nodes: list[str] = [meeting]
    left_edges: list[EdgeKeyTuple] = []
    cur = meeting
    while cur != source:
        prev_u, ek = parent_f[cur]
        left_edges.append((prev_u, cur, ek))
        left_nodes.append(prev_u)
        cur = prev_u
    left_nodes.reverse()
    left_edges.reverse()

    # Reconstruct meeting -> target
    right_nodes: list[str] = []
    right_edges: list[EdgeKeyTuple] = []
    cur = meeting
    while cur != target:
        next_v, ek = parent_b[cur]
        right_edges.append((cur, next_v, ek))
        right_nodes.append(next_v)
        cur = next_v

    return (tuple(left_nodes + right_nodes), tuple(left_edges + right_edges))


def compute_candidate_routes(
    graph: nx.MultiDiGraph,
    evidence_by_edge: dict[str, dict[str, FactorEvidence]],
    origin_node: str,
    destination_node: str,
    *,
    mode: str = "drive",
    detour_cap: float = 0.25,
    mu: float = DEFAULT_MU,
    prior: float = DEFAULT_PRIOR,
    nighttime: bool = False,
    lambdas: tuple[float, ...] = CANDIDATE_LAMBDAS,
) -> tuple[PathCandidate | None, list[PathCandidate], list[PathCandidate]]:
    """Generate fastest baseline and deduplicated lower-exposure candidate paths.

    Returns: (fastest, all_unique_candidates, eligible_within_cap_candidates)
    """
    if origin_node == destination_node:
        return (None, [], [])

    prep = get_prepared_graph(graph)
    metrics_cache: dict[str, EdgeMetrics] = {}

    graph_is_walk = any(
        d.get("mode") == "walk"
        for _, _, d in itertools.islice(graph.edges(data=True), 5)
    )
    time_mult = 1.0 if (mode == "walk" and graph_is_walk) else MODE_TIME_MULTIPLIERS.get(mode, 1.0)

    def get_metrics(data: dict) -> EdgeMetrics:
        edge_id = str(data["edge_id"])
        cached = metrics_cache.get(edge_id)
        if cached is not None:
            return cached
        ev = evidence_by_edge.get(edge_id, {})
        travel_min = float(data["travel_min"]) * time_mult
        m = compute_edge_metrics(
            edge_id=edge_id,
            travel_min=travel_min,
            evidence_map=ev,
            prior=prior,
            nighttime=nighttime,
            mode=mode,
        )
        metrics_cache[edge_id] = m
        return m

    def build_candidate(
        nodes: tuple[str, ...],
        edge_keys: tuple[EdgeKeyTuple, ...],
        lam: float,
    ) -> PathCandidate:
        edge_metrics: list[EdgeMetrics] = []
        total_dist_m = 0.0
        for u, v, k in edge_keys:
            data = graph[u][v][k]
            edge_metrics.append(get_metrics(data))
            total_dist_m += float(data["length_m"])
        evaluation = evaluate_route(edge_metrics, mode=mode)
        return PathCandidate(
            nodes=nodes,
            edge_keys=edge_keys,
            edge_metrics=tuple(edge_metrics),
            evaluation=evaluation,
            distance_km=total_dist_m / 1000.0,
            source_lambda=lam,
        )

    # 1. Fastest path by travel time only (ignores risk/confidence).
    fastest_raw = _bidirectional_astar(
        prep,
        origin_node,
        destination_node,
        weight_fn=lambda data, _k: float(data["travel_min"]) * time_mult,
        mode=mode,
        time_mult=time_mult,
    )
    if fastest_raw is None:
        return (None, [], [])

    fastest = build_candidate(fastest_raw[0], fastest_raw[1], lam=0.0)
    seen_keys: set[tuple[EdgeKeyTuple, ...]] = {fastest.edge_keys}
    all_candidates: list[PathCandidate] = [fastest]

    # 2. Approximate candidate search across lambda values using nonnegative CARRE cost.
    for lam in lambdas:
        if lam <= 0.0:
            continue

        def cost_fn(data: dict, _k: int, _lam: float = lam) -> float:
            m = get_metrics(data)
            return optimization_edge_cost(m.travel_min, m.risk, m.confidence, lam=_lam, mu=mu)

        cand_raw = _bidirectional_astar(prep, origin_node, destination_node, cost_fn, mode=mode, time_mult=time_mult)
        if cand_raw is None or cand_raw[1] in seen_keys:
            continue
        seen_keys.add(cand_raw[1])
        all_candidates.append(build_candidate(cand_raw[0], cand_raw[1], lam=lam))

    # 3. Also run a pure-risk-exposure search (high lambda, mu=0) to catch gentle detours.
    pure_risk_raw = _bidirectional_astar(
        prep,
        origin_node,
        destination_node,
        weight_fn=lambda data, _k: optimization_edge_cost(
            get_metrics(data).travel_min,
            get_metrics(data).risk,
            get_metrics(data).confidence,
            lam=25.0,
            mu=0.0,
        ),
        mode=mode,
        time_mult=time_mult,
    )
    if pure_risk_raw is not None and pure_risk_raw[1] not in seen_keys:
        seen_keys.add(pure_risk_raw[1])
        all_candidates.append(build_candidate(pure_risk_raw[0], pure_risk_raw[1], lam=25.0))

    max_allowed_min = fastest.evaluation.travel_min * (1.0 + max(0.0, detour_cap))
    eligible = [
        c for c in all_candidates if c.evaluation.travel_min <= max_allowed_min + 1e-9
    ]
    return (fastest, all_candidates, eligible)


def build_geojson_coordinates(graph: nx.MultiDiGraph, edge_keys: tuple[EdgeKeyTuple, ...]) -> list[list[float]]:
    """Return ordered [longitude, latitude] coordinate pairs for GeoJSON LineString."""
    coords: list[list[float]] = []
    for idx, (u, v, k) in enumerate(edge_keys):
        edge_data = graph[u][v][k]
        geom = edge_data.get("geometry")
        if geom and isinstance(geom, list) and len(geom) >= 2:
            segment = [[float(pt[0]), float(pt[1])] for pt in geom]
        else:
            u_data = graph.nodes[u]
            v_data = graph.nodes[v]
            segment = [
                [float(u_data["lon"]), float(u_data["lat"])],
                [float(v_data["lon"]), float(v_data["lat"])],
            ]
        if idx > 0 and coords and segment:
            if abs(coords[-1][0] - segment[0][0]) < 1e-7 and abs(coords[-1][1] - segment[0][1]) < 1e-7:
                coords.extend(segment[1:])
                continue
        coords.extend(segment)
    return coords
