"""Graph routing tests: one-way roads, parallel edges, disconnected nodes, closures, detour cap."""

from __future__ import annotations

import networkx as nx

from app.risk.carre import FACTOR_WEIGHTS, FactorEvidence
from app.routing.engine import compute_candidate_routes


def _make_evidence(val: float, q: float = 0.85) -> dict[str, FactorEvidence]:
    return {f: FactorEvidence(f, val, q) for f in FACTOR_WEIGHTS}


def test_one_way_road_respected():
    g = nx.MultiDiGraph()
    g.add_node("A", lat=19.88, lon=75.31)
    g.add_node("B", lat=19.88, lon=75.32)
    g.add_edge("A", "B", key=0, edge_id="AB", length_m=500, travel_min=2.0, access=["drive"], is_closed=False)

    fastest_ab, _, _ = compute_candidate_routes(g, {"AB": _make_evidence(0.3)}, "A", "B")
    fastest_ba, _, _ = compute_candidate_routes(g, {"AB": _make_evidence(0.3)}, "B", "A")
    assert fastest_ab is not None
    assert fastest_ba is None


def test_parallel_edges_preserved_and_safer_lane_selected():
    g = nx.MultiDiGraph()
    g.add_node("A", lat=19.88, lon=75.31)
    g.add_node("B", lat=19.88, lon=75.32)
    # Key 0: fast but high-risk main road
    g.add_edge("A", "B", key=0, edge_id="MAIN", length_m=1000, travel_min=10.0, access=["drive"], is_closed=False)
    # Key 1: slightly slower (+20%) but much lower risk service lane
    g.add_edge("A", "B", key=1, edge_id="SVC", length_m=1050, travel_min=12.0, access=["drive"], is_closed=False)

    ev = {"MAIN": _make_evidence(0.85), "SVC": _make_evidence(0.15)}
    fastest, all_cands, eligible = compute_candidate_routes(g, ev, "A", "B", detour_cap=0.25)
    assert fastest is not None
    assert fastest.edge_keys[0][2] == 0
    assert len(all_cands) >= 2
    assert any(c.edge_keys[0][2] == 1 for c in eligible)

    # Under a tight 10% cap, the +20% service lane must NOT be eligible
    _, _, eligible_tight = compute_candidate_routes(g, ev, "A", "B", detour_cap=0.10)
    assert all(c.edge_keys[0][2] == 0 for c in eligible_tight)


def test_closed_edge_excluded():
    g = nx.MultiDiGraph()
    g.add_node("A", lat=19.88, lon=75.31)
    g.add_node("B", lat=19.88, lon=75.32)
    g.add_edge("A", "B", key=0, edge_id="CLOSED", length_m=500, travel_min=1.0, access=["drive"], is_closed=True)
    fastest, _, _ = compute_candidate_routes(g, {"CLOSED": _make_evidence(0.1)}, "A", "B")
    assert fastest is None


def test_disconnected_nodes_return_none():
    g = nx.MultiDiGraph()
    g.add_node("A", lat=19.88, lon=75.31)
    g.add_node("B", lat=19.89, lon=75.33)
    fastest, _, _ = compute_candidate_routes(g, {}, "A", "B")
    assert fastest is None
