"""Deterministic, disconnected-network, and API integration tests for v2.0 Phase 2 Risk-Aware Routing."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import networkx as nx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.risk.carre import FACTOR_WEIGHTS, FactorEvidence
from app.routing.risk_router import (
    RiskCostConfig,
    compute_nonnegative_edge_cost,
    is_edge_accessible,
    plan_risk_aware_routes,
)

REF_NOW = datetime(2026, 12, 22, 18, 0, 0, tzinfo=timezone.utc)


def _fresh_ev(val: float, *, synthetic: bool = False) -> dict[str, FactorEvidence]:
    ts = (REF_NOW - timedelta(minutes=15)).isoformat()
    exp = (REF_NOW + timedelta(hours=2)).isoformat()
    return {
        f: FactorEvidence(
            factor=f,
            value=val,
            quality=0.85,
            is_expired=False,
            is_synthetic=synthetic,
            observed_at=ts,
            expires_at=exp,
            source_id="src-official" if not synthetic else "src-demo",
        )
        for f in FACTOR_WEIGHTS
    }


def _build_four_corridor_graph() -> tuple[nx.MultiDiGraph, dict[str, dict[str, FactorEvidence]]]:
    """Deterministic graph where shortest-distance, fastest, balanced, and lower-risk are ALL distinct."""
    g = nx.MultiDiGraph()
    g.add_node("S", lat=19.8800, lon=75.3100)
    g.add_node("T", lat=19.8800, lon=75.3400)

    # Corridor 0: shortest distance (2.0 km), slow (12 min), very risky (0.90)
    g.add_edge("S", "T", key=0, edge_id="E_SHORT", name="Short Congested Lane", length_m=2000.0, travel_min=12.0, access=["drive"], is_closed=False)
    # Corridor 1: fastest (10.0 min), 2.5 km, high risk (0.85)
    g.add_edge("S", "T", key=1, edge_id="E_FAST", name="Fast Highway", length_m=2500.0, travel_min=10.0, access=["drive"], is_closed=False)
    # Corridor 2: balanced (10.4 min, +4%), 2.6 km, low-moderate risk (0.25)
    g.add_edge("S", "T", key=2, edge_id="E_BAL", name="Balanced Arterial", length_m=2600.0, travel_min=10.4, access=["drive"], is_closed=False)
    # Corridor 3: lower estimated risk (12.4 min, +24%), 2.75 km, very low risk (0.05)
    g.add_edge("S", "T", key=3, edge_id="E_SAFE", name="Lit Low-Risk Corridor", length_m=2750.0, travel_min=12.4, access=["drive"], is_closed=False)

    ev = {
        "E_SHORT": _fresh_ev(0.90),
        "E_FAST": _fresh_ev(0.85),
        "E_BAL": _fresh_ev(0.25),
        "E_SAFE": _fresh_ev(0.05),
    }
    return g, ev


def test_distinct_routes_optimized_and_astar_matches_dijkstra() -> None:
    """Router genuinely optimizes risk costs rather than merely annotating the shortest path."""
    g, ev = _build_four_corridor_graph()
    cfg = RiskCostConfig(
        alpha_balanced=0.8,
        beta_balanced=0.1,
        alpha_lower_risk=6.0,
        beta_lower_risk=0.5,
        detour_cap_time=0.25,
        detour_cap_distance=0.50,
    )

    astar_res = plan_risk_aware_routes(g, ev, "S", "T", nighttime=True, cost_config=cfg, reference_time=REF_NOW, use_dijkstra=False)
    dijk_res = plan_risk_aware_routes(g, ev, "S", "T", nighttime=True, cost_config=cfg, reference_time=REF_NOW, use_dijkstra=True)

    assert astar_res is not None and dijk_res is not None
    assert astar_res.routes["shortest_distance"].segments[0].edge_id == "E_SHORT"
    assert astar_res.routes["fastest"].segments[0].edge_id == "E_FAST"
    assert astar_res.routes["balanced"].segments[0].edge_id == "E_BAL"
    assert astar_res.routes["lower_estimated_risk"].segments[0].edge_id == "E_SAFE"
    assert astar_res.recommended_alternative == "lower_estimated_risk"

    # A* with admissible heuristic matches Dijkstra on every objective
    for kind in ("shortest_distance", "fastest", "balanced", "lower_estimated_risk"):
        ra = astar_res.routes[kind]
        rd = dijk_res.routes[kind]
        assert ra.edge_keys == rd.edge_keys
        assert ra.travel_min == rd.travel_min
        assert ra.distance_km == rd.distance_km
        assert ra.exposure_risk_min == rd.exposure_risk_min

    # Baseline comparisons cover both balanced & lower_risk against BOTH fastest & shortest_distance
    pairs = {(c.candidate_kind, c.baseline_kind) for c in astar_res.baseline_comparisons}
    assert pairs == {
        ("balanced", "fastest"),
        ("balanced", "shortest_distance"),
        ("lower_estimated_risk", "fastest"),
        ("lower_estimated_risk", "shortest_distance"),
    }
    low_vs_fast = next(
        c for c in astar_res.baseline_comparisons if c.candidate_kind == "lower_estimated_risk" and c.baseline_kind == "fastest"
    )
    assert low_vs_fast.exposure_delta_risk_min < 0.0
    assert low_vs_fast.time_delta_min > 0.0
    assert "not a crash-reduction guarantee" in low_vs_fast.note.lower()


def test_missing_evidence_never_treated_as_zero_risk() -> None:
    """When travel times match, router MUST prefer genuinely observed low-risk over missing data."""
    g = nx.MultiDiGraph()
    g.add_node("A", lat=19.88, lon=75.31)
    g.add_node("B", lat=19.88, lon=75.33)
    g.add_edge("A", "B", key=0, edge_id="E_UNKNOWN", name="Unobserved Road", length_m=1500.0, travel_min=5.0, access=["drive"], is_closed=False)
    g.add_edge("A", "B", key=1, edge_id="E_KNOWN_LOW", name="Observed Low-Risk Road", length_m=1500.0, travel_min=5.0, access=["drive"], is_closed=False)

    ev = {"E_KNOWN_LOW": _fresh_ev(0.05)}  # E_UNKNOWN has NO observations at all
    res = plan_risk_aware_routes(g, ev, "A", "B", reference_time=REF_NOW)
    assert res is not None
    assert res.routes["balanced"].segments[0].edge_id == "E_KNOWN_LOW"
    assert res.routes["lower_estimated_risk"].segments[0].edge_id == "E_KNOWN_LOW"

    # Also verify unobserved risk proxy is 0.50 (neutral prior), NOT 0.0
    unknown_only_g = nx.MultiDiGraph()
    unknown_only_g.add_node("A", lat=19.88, lon=75.31)
    unknown_only_g.add_node("B", lat=19.88, lon=75.33)
    unknown_only_g.add_edge("A", "B", key=0, edge_id="E_U", name="Unknown Only", length_m=1000.0, travel_min=4.0, access=["drive"], is_closed=False)
    res_u = plan_risk_aware_routes(unknown_only_g, {}, "A", "B", reference_time=REF_NOW)
    assert res_u is not None
    assert res_u.routes["fastest"].segments[0].risk == 0.5
    assert res_u.routes["fastest"].segments[0].uncertainty == 1.0
    assert res_u.routes["fastest"].evidence_summary.evidence_status == "insufficient_evidence"
    assert res_u.recommended_alternative is None


def test_legal_access_direction_and_mode_restrictions() -> None:
    """Enforce one-way edges, closures, OSM access=private/no, and mode-specific highways."""
    assert is_edge_accessible({"is_closed": True, "access": ["drive"]}, "drive") is False
    assert is_edge_accessible({"is_closed": False, "access": ["drive"], "osm_tags": {"access": "private"}}, "drive") is False
    assert is_edge_accessible({"is_closed": False, "access": ["drive"], "osm_tags": {"access": "no"}}, "walk") is False
    assert is_edge_accessible({"is_closed": False, "access": ["drive"], "osm_tags": {"highway": "motorway"}}, "walk") is False
    assert is_edge_accessible({"is_closed": False, "access": ["drive"], "osm_tags": {"highway": "footway"}}, "drive") is False
    assert is_edge_accessible({"is_closed": False, "access": ["walk"], "osm_tags": {"highway": "footway"}}, "walk") is True

    g = nx.MultiDiGraph()
    g.add_node("A", lat=19.88, lon=75.31)
    g.add_node("B", lat=19.88, lon=75.32)
    # One-way private shortcut blocked; only public motorway remains (blocked for walk!)
    g.add_edge("A", "B", key=0, edge_id="PRIV", length_m=500, travel_min=1.0, access=["drive"], is_closed=False, osm_tags={"access": "private"})
    g.add_edge("A", "B", key=1, edge_id="MW", length_m=600, travel_min=1.2, access=["drive"], is_closed=False, osm_tags={"highway": "motorway"})

    res_drive = plan_risk_aware_routes(g, {}, "A", "B", mode="drive", reference_time=REF_NOW)
    res_drive_rev = plan_risk_aware_routes(g, {}, "B", "A", mode="drive", reference_time=REF_NOW)
    res_walk = plan_risk_aware_routes(g, {}, "A", "B", mode="walk", reference_time=REF_NOW)

    assert res_drive is not None and res_drive.routes["fastest"].segments[0].edge_id == "MW"
    assert res_drive_rev is None  # one-way respected
    assert res_walk is None  # motorway blocked for pedestrians, private blocked for all


def test_detour_cap_and_nonnegative_cost_validation() -> None:
    """Reject negative cost weights and flag excessive detours as ineligible."""
    with pytest.raises(ValueError):
        RiskCostConfig(alpha_balanced=-0.5)
    with pytest.raises(ValueError):
        RiskCostConfig(beta_lower_risk=-0.1)
    with pytest.raises(ValueError):
        RiskCostConfig(detour_cap_time=-0.1)
    with pytest.raises(ValueError):
        compute_nonnegative_edge_cost(5.0, 0.5, 0.5, alpha=-1.0, beta=0.2)

    g = nx.MultiDiGraph()
    g.add_node("A", lat=19.88, lon=75.31)
    g.add_node("B", lat=19.88, lon=75.33)
    g.add_edge("A", "B", key=0, edge_id="FAST", length_m=1000, travel_min=10.0, access=["drive"], is_closed=False)
    g.add_edge("A", "B", key=1, edge_id="HUGE_DETOUR", length_m=3000, travel_min=20.0, access=["drive"], is_closed=False)
    ev = {"FAST": _fresh_ev(0.95), "HUGE_DETOUR": _fresh_ev(0.02)}

    res = plan_risk_aware_routes(
        g,
        ev,
        "A",
        "B",
        cost_config=RiskCostConfig(alpha_lower_risk=10.0, detour_cap_time=0.25, detour_cap_distance=0.40),
        reference_time=REF_NOW,
    )
    assert res is not None
    # The +100% detour is found by risk optimization but honestly marked ineligible!
    assert res.routes["lower_estimated_risk"].segments[0].edge_id == "HUGE_DETOUR"
    assert res.routes["lower_estimated_risk"].eligible_within_cap is False
    assert res.recommended_alternative is None
    assert any("exceeds detour limit" in w.lower() for w in res.warnings)


def test_disconnected_network_returns_none() -> None:
    g = nx.MultiDiGraph()
    g.add_node("A", lat=19.88, lon=75.31)
    g.add_node("B", lat=19.89, lon=75.32)
    g.add_node("C", lat=19.90, lon=75.33)
    g.add_edge("A", "B", key=0, edge_id="AB", length_m=500, travel_min=2.0, access=["drive"], is_closed=False)
    assert plan_risk_aware_routes(g, {}, "A", "C", reference_time=REF_NOW) is None


def test_v2_routes_plan_api_integration_and_validation() -> None:
    with TestClient(app) as client:
        req = {
            "origin": {"lat": 19.9016, "lon": 75.3118},
            "destination": {"lat": 19.8775, "lon": 75.3575},
            "mode": "drive",
            "detour_cap": 0.25,
        }
        r_astar = client.post("/api/v2/routes/plan", json=req)
        r_dijk = client.post("/api/v2/routes/plan", json={**req, "use_dijkstra": True})

        assert r_astar.status_code == 200
        assert r_dijk.status_code == 200
        body = r_astar.json()
        body_d = r_dijk.json()

        assert body["algorithm"] == "bidirectional_astar_admissible"
        assert body_d["algorithm"] == "dijkstra"
        kinds = {r["kind"] for r in body["routes"]}
        assert kinds == {"shortest_distance", "fastest", "balanced", "lower_estimated_risk"}
        assert len(body["baseline_comparisons"]) == 4
        assert "not validated probabilities" in body["disclaimer"].lower()

        for route in body["routes"]:
            assert route["geometry"]["type"] == "LineString"
            assert len(route["geometry"]["coordinates"]) >= 2
            assert route["evidence_summary"]["evidence_status"] in ("sufficient", "limited", "insufficient_evidence")
            assert len(route["risk_breakdown"]) >= 1

        # A* and Dijkstra agree on every baseline travel_min & distance_km
        by_kind_a = {r["kind"]: r for r in body["routes"]}
        by_kind_d = {r["kind"]: r for r in body_d["routes"]}
        for k in kinds:
            assert by_kind_a[k]["travel_min"] == by_kind_d[k]["travel_min"]
            assert by_kind_a[k]["distance_km"] == by_kind_d[k]["distance_km"]

        # Validation: reject negative cost weight & extra fields
        bad = client.post(
            "/api/v2/routes/plan",
            json={**req, "cost_config": {"alpha_balanced": -2.0}},
        )
        assert bad.status_code == 422
        extra = client.post("/api/v2/routes/plan", json={**req, "rogue": 1})
        assert extra.status_code == 422

        # Existing v1 endpoint remains intact
        v1 = client.post("/api/v1/routes/compare", json=req)
        assert v1.status_code == 200
