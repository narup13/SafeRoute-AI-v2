"""Regression tests for evidence pipeline, weather overlay, coordinate snapping, and route deduplication."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import networkx as nx
from fastapi.testclient import TestClient

from app.data.loader import load_snapshot
from app.main import app
from app.risk.carre import FACTOR_WEIGHTS, FactorEvidence
from app.risk.evidence_engine import EvidenceObservation, evaluate_edge_evidence
from app.routers.routes_v2 import _apply_weather_overlay, _deduplicate_routes
from app.routing.engine import snap_to_nearest_node
from app.routing.risk_router import (
    RiskCostConfig,
    is_edge_accessible,
    plan_risk_aware_routes,
)
from app.services.hazard_trust import (
    build_hazard_evidence_overlay,
    match_coordinate_to_edge,
    snap_coordinate_to_edge_id,
)
from app.services.weather_service import WeatherSnapshot

REF_NOW = datetime(2026, 12, 28, 12, 0, 0, tzinfo=timezone.utc)


def _obs(factor: str, val: float, source_id: str, ev_type: str = "official_verified", hours_ago: float = 1.0, expired: bool = False) -> EvidenceObservation:
    ts = (REF_NOW - timedelta(hours=hours_ago)).isoformat()
    exp = (REF_NOW - timedelta(minutes=1)).isoformat() if expired else (REF_NOW + timedelta(hours=12)).isoformat()
    return EvidenceObservation(
        factor=factor,
        value=val,
        source_id=source_id,
        evidence_type=ev_type,  # type: ignore[arg-type]
        observed_at=ts,
        expires_at=exp,
        is_expired=expired,
    )


def _make_full_ev(val: float, source_id: str = "src-official", hours_ago: float = 0.5) -> dict[str, FactorEvidence]:
    ts = (REF_NOW - timedelta(hours=hours_ago)).isoformat()
    exp = (REF_NOW + timedelta(hours=24)).isoformat()
    return {
        f: FactorEvidence(
            factor=f,
            value=val,
            quality=0.88,
            is_expired=False,
            is_synthetic=False,
            observed_at=ts,
            expires_at=exp,
            source_id=source_id,
        )
        for f in FACTOR_WEIGHTS
    }


def test_zero_evidence_neutral_prior_and_no_recommendation() -> None:
    g = nx.MultiDiGraph()
    g.add_node("A", lat=19.88, lon=75.31)
    g.add_node("B", lat=19.88, lon=75.33)
    g.add_edge("A", "B", key=0, edge_id="E1", length_m=1500.0, travel_min=5.0, access=["drive"], is_closed=False)
    g.add_edge("A", "B", key=1, edge_id="E2", length_m=1400.0, travel_min=6.0, access=["drive"], is_closed=False)

    res = plan_risk_aware_routes(g, {}, "A", "B", mode="drive", reference_time=REF_NOW)
    assert res is not None
    assert res.recommended_alternative is None
    assert res.routes["fastest"].evidence_summary.base_safety_score == 50.0
    assert res.routes["fastest"].evidence_summary.evidence_confidence_score == 0.0
    assert res.routes["fastest"].evidence_summary.unknown_distance_share == 1.0
    assert res.routes["fastest"].evidence_summary.evidence_status == "insufficient_evidence"
    assert res.routes["fastest"].edge_keys == res.routes["balanced"].edge_keys == res.routes["lower_estimated_risk"].edge_keys
    assert res.routes["shortest_distance"].edge_keys != res.routes["fastest"].edge_keys


def test_partial_regional_weather_overlay_works_on_empty_base_and_caps_confidence() -> None:
    wx = WeatherSnapshot(
        status="live",
        hazard_value=0.20,
        quality=0.78,
        condition="Overcast",
        temperature_c=24.0,
        precipitation_mm=0.0,
        wind_speed_kmh=8.0,
        visibility_m=10000.0,
        weather_code=3,
        observed_at=REF_NOW.isoformat(),
        expires_at=(REF_NOW + timedelta(hours=1)).isoformat(),
        source_id="src-open-meteo",
    )
    # Bug regression: previously iterating base_evidence.items() dropped weather when base_evidence={}
    merged = _apply_weather_overlay(["OSM-1", "OSM-2"], {}, wx)
    assert set(merged.keys()) == {"OSM-1", "OSM-2"}
    assert merged["OSM-1"]["weather"].source_id == "src-open-meteo"

    # Sparse single-factor (20% coverage) MUST remain insufficient_evidence and cap confidence < 40
    ea = evaluate_edge_evidence(
        "OSM-1",
        [_obs("weather", 0.20, "src-open-meteo", "regional_weather", hours_ago=0.1)],
        reference_time=REF_NOW,
    )
    assert ea.evidence_status == "insufficient_evidence"
    assert ea.components.coverage == 0.2
    assert ea.evidence_confidence_score < 40.0
    assert ea.evidence_confidence_score > 0.0


def test_verified_stale_and_conflicting_evidence_behaviors() -> None:
    verified = evaluate_edge_evidence(
        "E-VER",
        [
            _obs("accident_history", 0.1, "src-official", "official_verified"),
            _obs("road_surface", 0.15, "src-audit", "moderator_verified_audit"),
            _obs("lighting", 0.1, "src-osm-tags", "osm_tag"),
            _obs("weather", 0.1, "src-open-meteo", "regional_weather"),
        ],
        reference_time=REF_NOW,
        nighttime=True,
    )
    assert verified.evidence_status == "sufficient"
    assert verified.evidence_confidence_score >= 60.0

    stale = evaluate_edge_evidence(
        "E-STALE",
        [_obs("weather", 0.0, "src-open-meteo", "regional_weather", hours_ago=48.0, expired=True)],
        reference_time=REF_NOW,
    )
    assert stale.evidence_status == "insufficient_evidence"
    assert "weather" in stale.stale_factors
    assert stale.base_safety_score == 50.0  # neutral prior, NOT safe 100

    conflicting = evaluate_edge_evidence(
        "E-CONF",
        [
            _obs("road_surface", 0.1, "src-a", "moderator_verified_audit"),
            _obs("road_surface", 0.9, "src-b", "moderator_verified_audit"),
            _obs("accident_history", 0.2, "src-official", "official_verified"),
            _obs("lighting", 0.2, "src-osm-tags", "osm_tag"),
            _obs("weather", 0.2, "src-open-meteo", "regional_weather"),
        ],
        reference_time=REF_NOW,
    )
    assert "road_surface" in conflicting.conflict_factors
    assert conflicting.evidence_status != "sufficient"


def test_deduplicate_identical_and_distinct_routes() -> None:
    routes_dup = [
        {"kind": "fastest", "label": "Fastest", "edge_ids": ["E1", "E2"]},
        {"kind": "balanced", "label": "Balanced", "edge_ids": ["E1", "E2"]},
        {"kind": "lower_estimated_risk", "label": "Lower estimated risk", "edge_ids": ["E1", "E2"]},
        {"kind": "shortest_distance", "label": "Shortest distance", "edge_ids": ["E3", "E4", "E5"]},
    ]
    distinct, summary = _deduplicate_routes(routes_dup)
    assert summary == {"total_candidates": 4, "distinct_physical_routes": 2, "duplicate_count": 2}
    assert len(distinct) == 2
    assert distinct[0]["optimization_labels"] == ["fastest", "balanced", "lower_estimated_risk"]
    assert distinct[0]["is_combined"] is True
    assert distinct[1]["optimization_labels"] == ["shortest_distance"]
    assert distinct[1]["is_combined"] is False
    assert routes_dup[1]["duplicate_of_kind"] == "fastest"
    assert routes_dup[0]["path_signature"] == routes_dup[1]["path_signature"]
    assert routes_dup[0]["path_signature"] != routes_dup[3]["path_signature"]

    # 4 genuinely distinct routes -> 0 duplicates
    routes_all_distinct = [
        {"kind": "fastest", "label": "Fastest", "edge_ids": ["A"]},
        {"kind": "balanced", "label": "Balanced", "edge_ids": ["B"]},
        {"kind": "lower_estimated_risk", "label": "Lower estimated risk", "edge_ids": ["C"]},
        {"kind": "shortest_distance", "label": "Shortest distance", "edge_ids": ["D"]},
    ]
    distinct4, summary4 = _deduplicate_routes(routes_all_distinct)
    assert len(distinct4) == 4
    assert summary4["duplicate_count"] == 0


def test_no_eligible_safer_alternative_when_detour_exceeds_cap() -> None:
    g = nx.MultiDiGraph()
    g.add_node("S", lat=19.88, lon=75.31)
    g.add_node("T", lat=19.88, lon=75.33)
    g.add_edge("S", "T", key=0, edge_id="FAST", length_m=1000.0, travel_min=10.0, access=["drive"], is_closed=False)
    g.add_edge("S", "T", key=1, edge_id="SAFE_FAR", length_m=2800.0, travel_min=19.0, access=["drive"], is_closed=False)
    ev = {"FAST": _make_full_ev(0.90), "SAFE_FAR": _make_full_ev(0.05)}
    res = plan_risk_aware_routes(
        g, ev, "S", "T",
        cost_config=RiskCostConfig(alpha_lower_risk=8.0, detour_cap_time=0.25, detour_cap_distance=0.40),
        reference_time=REF_NOW,
    )
    assert res is not None
    assert res.routes["lower_estimated_risk"].eligible_within_cap is False
    assert res.recommended_alternative is None


def test_mode_access_restrictions_car_motorcycle_walk() -> None:
    assert is_edge_accessible({"is_closed": False, "access": ["drive"], "osm_tags": {"highway": "motorway"}}, "drive") is True
    assert is_edge_accessible({"is_closed": False, "access": ["drive"], "osm_tags": {"highway": "motorway"}}, "walk") is False
    assert is_edge_accessible({"is_closed": False, "access": ["drive"], "osm_tags": {"highway": "footway"}}, "drive") is False
    assert is_edge_accessible({"is_closed": False, "access": ["drive"], "osm_tags": {"highway": "footway"}}, "two_wheeler") is False
    assert is_edge_accessible({"is_closed": False, "access": ["drive"], "osm_tags": {"highway": "residential"}}, "two_wheeler") is True
    assert is_edge_accessible({"is_closed": False, "access": ["drive"], "osm_tags": {"access": "private"}}, "drive") is False
    assert is_edge_accessible({"is_closed": False, "access": ["drive"], "osm_tags": {"access": "private"}}, "two_wheeler") is False
    assert is_edge_accessible({"is_closed": False, "access": ["walk"], "osm_tags": {"access": "private"}}, "walk") is False


def test_coordinate_only_hazard_snaps_within_tolerance_only() -> None:
    g = nx.MultiDiGraph()
    g.add_node("N1", lat=19.8800, lon=75.3200)
    g.add_node("N2", lat=19.8800, lon=75.3220)
    g.add_edge(
        "N1", "N2", key=0, edge_id="E-MATCH",
        geometry=[[75.3200, 19.8800], [75.3220, 19.8800]],
        length_m=210.0, travel_min=0.4, access=["drive"], is_closed=False,
    )
    hit = snap_coordinate_to_edge_id(g, 19.8802, 75.3210, max_distance_m=100.0)
    assert hit is not None and hit[0] == "E-MATCH" and hit[1] < 30.0
    miss = snap_coordinate_to_edge_id(g, 19.8900, 75.3210, max_distance_m=100.0)
    assert miss is None

    overlay, warnings = build_hazard_evidence_overlay(
        [
            {
                "id": "hz-pin",
                "type": "flooding",
                "edge_id": None,
                "location": {"lat": 19.8802, "lon": 75.3210},
                "status": "pending",
                "provisional_warning": True,
                "trust_score": 0.36,
                "severity": 0.90,
                "created_at": REF_NOW.isoformat(),
                "expires_at": (REF_NOW + timedelta(hours=6)).isoformat(),
            }
        ],
        reference_time=REF_NOW,
        graph=g,
        max_snap_distance_m=100.0,
    )
    assert "E-MATCH" in overlay
    assert len(warnings) == 1
    assert warnings[0]["verified"] is False


def test_ambiguous_parallel_flyover_opposing_and_mode_snapping() -> None:
    # 1. Parallel roads within ambiguity margin -> ambiguous (NEVER guessed)
    gp = nx.MultiDiGraph()
    gp.add_node("A", lat=19.8800, lon=75.3200)
    gp.add_node("B", lat=19.8800, lon=75.3220)
    gp.add_node("C", lat=19.8801, lon=75.3200)
    gp.add_node("D", lat=19.8801, lon=75.3220)
    gp.add_edge("A", "B", key=0, edge_id="E-MAIN", geometry=[[75.3200, 19.8800], [75.3220, 19.8800]], access=["drive"])
    gp.add_edge("C", "D", key=0, edge_id="E-SVC", geometry=[[75.3200, 19.8801], [75.3220, 19.8801]], access=["drive"])
    par = match_coordinate_to_edge(gp, 19.88004, 75.3210, max_distance_m=100.0, ambiguity_margin_m=15.0, mode="drive")
    assert par.status == "ambiguous"
    assert par.edge_id is None
    assert snap_coordinate_to_edge_id(gp, 19.88004, 75.3210, mode="drive") is None

    # Ambiguous urgent hazard produces provisional corridor warning WITHOUT assigning to a guessed edge
    ov_amb, warn_amb = build_hazard_evidence_overlay(
        [
            {
                "id": "hz-amb",
                "type": "obstruction",
                "edge_id": None,
                "location": {"lat": 19.88004, "lon": 75.3210},
                "status": "pending",
                "provisional_warning": True,
                "trust_score": 0.36,
                "severity": 0.85,
                "created_at": REF_NOW.isoformat(),
                "expires_at": (REF_NOW + timedelta(hours=6)).isoformat(),
            }
        ],
        reference_time=REF_NOW,
        graph=gp,
        mode="drive",
    )
    assert ov_amb == {}
    assert len(warn_amb) == 1
    assert "ambiguous" in warn_amb[0]["message"].lower()

    # 2. Opposing one-way carriageways sharing the same corridor -> ambiguous
    go = nx.MultiDiGraph()
    go.add_node("N1", lat=19.8800, lon=75.3200)
    go.add_node("N2", lat=19.8800, lon=75.3220)
    go.add_edge("N1", "N2", key=0, edge_id="E-EAST", geometry=[[75.3200, 19.8800], [75.3220, 19.8800]], access=["drive"])
    go.add_edge("N2", "N1", key=0, edge_id="E-WEST", geometry=[[75.3220, 19.8800], [75.3200, 19.8800]], access=["drive"])
    opp = match_coordinate_to_edge(go, 19.88005, 75.3210, mode="drive")
    assert opp.status == "ambiguous"
    assert opp.edge_id is None
    assert "opposing" in opp.reason.lower()

    # 3. Flyover / bridge vs surface road -> ambiguous
    gf = nx.MultiDiGraph()
    gf.add_node("A", lat=19.8800, lon=75.3200)
    gf.add_node("B", lat=19.8800, lon=75.3220)
    gf.add_edge("A", "B", key=0, edge_id="E-GROUND", geometry=[[75.3200, 19.8800], [75.3220, 19.8800]], access=["drive"], osm_tags={"bridge": None})
    gf.add_edge("A", "B", key=1, edge_id="E-FLYOVER", geometry=[[75.3200, 19.88015], [75.3220, 19.88015]], access=["drive"], osm_tags={"bridge": "yes"})
    fly = match_coordinate_to_edge(gf, 19.88001, 75.3210, mode="drive")
    assert fly.status == "ambiguous"
    assert fly.edge_id is None
    assert "flyover" in fly.reason.lower()

    # 4. Mode filter excludes footway when matching drive hazards -> uniquely matches drive road
    gm = nx.MultiDiGraph()
    gm.add_node("A", lat=19.8800, lon=75.3200)
    gm.add_node("B", lat=19.8800, lon=75.3220)
    gm.add_edge("A", "B", key=0, edge_id="E-DRIVE", geometry=[[75.3200, 19.8800], [75.3220, 19.8800]], access=["drive"], osm_tags={"highway": "primary"})
    gm.add_edge("A", "B", key=1, edge_id="E-FOOT", geometry=[[75.3200, 19.88002], [75.3220, 19.88002]], access=["walk"], osm_tags={"highway": "footway"})
    drv_match = match_coordinate_to_edge(gm, 19.88001, 75.3210, mode="drive")
    assert drv_match.status == "matched"
    assert drv_match.edge_id == "E-DRIVE"


def test_weather_overlay_unavailable_and_stale_preserves_fresher_edge() -> None:
    fresh_edge_wx = FactorEvidence(
        factor="weather",
        value=0.72,
        quality=0.85,
        is_expired=False,
        is_synthetic=False,
        observed_at=REF_NOW.isoformat(),
        source_id="src-edge-sensor",
    )
    base = {"E1": {"weather": fresh_edge_wx}, "E2": {}}

    # Unavailable weather -> never fabricates weather values
    unavail = WeatherSnapshot(
        status="unavailable",
        hazard_value=None,
        quality=0.0,
        condition="Live weather unavailable",
        temperature_c=None,
        precipitation_mm=None,
        wind_speed_kmh=None,
        visibility_m=None,
        weather_code=None,
        observed_at=None,
        expires_at=None,
    )
    res_unavail = _apply_weather_overlay(["E1", "E2"], base, unavail)
    assert "weather" not in res_unavail["E2"]
    assert res_unavail["E1"]["weather"].source_id == "src-edge-sensor"

    # Stale regional weather -> fills missing E2, preserves higher-quality E1 sensor
    stale_wx = WeatherSnapshot(
        status="stale",
        hazard_value=0.20,
        quality=0.39,
        condition="Overcast (cached/stale)",
        temperature_c=23.0,
        precipitation_mm=0.0,
        wind_speed_kmh=5.0,
        visibility_m=8000.0,
        weather_code=3,
        observed_at=(REF_NOW - timedelta(hours=3)).isoformat(),
        expires_at=(REF_NOW + timedelta(minutes=30)).isoformat(),
        source_id="src-open-meteo",
    )
    res_stale = _apply_weather_overlay(["E1", "E2"], base, stale_wx)
    assert res_stale["E1"]["weather"].source_id == "src-edge-sensor"
    assert res_stale["E2"]["weather"].source_id == "src-open-meteo"


def test_deduplication_preserves_distance_time_geometry_and_risk() -> None:
    geom = [[75.31, 19.90], [75.35, 19.87]]
    raw = [
        {"kind": "fastest", "label": "Fastest", "edge_ids": ["E1", "E2"], "travel_min": 13.79, "distance_km": 6.291, "exposure_risk_min": 6.9, "score": 50.0, "confidence": 0.0, "geometry": {"type": "LineString", "coordinates": geom}},
        {"kind": "balanced", "label": "Balanced", "edge_ids": ["E1", "E2"], "travel_min": 13.79, "distance_km": 6.291, "exposure_risk_min": 6.9, "score": 50.0, "confidence": 0.0, "geometry": {"type": "LineString", "coordinates": geom}},
        {"kind": "shortest_distance", "label": "Shortest distance", "edge_ids": ["E3"], "travel_min": 15.01, "distance_km": 6.198, "exposure_risk_min": 7.51, "score": 50.0, "confidence": 0.0, "geometry": {"type": "LineString", "coordinates": geom}},
    ]
    distinct, _ = _deduplicate_routes(raw)
    assert distinct[0]["travel_min"] == 13.79
    assert distinct[0]["distance_km"] == 6.291
    assert distinct[0]["exposure_risk_min"] == 6.9
    assert distinct[0]["score"] == 50.0
    assert distinct[0]["confidence"] == 0.0
    assert distinct[0]["geometry"]["coordinates"] == geom
    assert distinct[1]["distance_km"] == 6.198


def test_real_osm_pilot_reproduces_two_distinct_paths_and_honest_api_fields() -> None:
    root = Path(__file__).resolve().parents[2]
    drive_gz = root / "data" / "pilot" / "osm_csn_drive.json.gz"
    snap = load_snapshot(drive_gz)
    so = snap_to_nearest_node(snap.graph, 19.9016, 75.3118, 1200.0)
    sd = snap_to_nearest_node(snap.graph, 19.8775, 75.3575, 1200.0)
    assert so is not None and sd is not None

    plan = plan_risk_aware_routes(snap.graph, snap.evidence_by_edge, so[0], sd[0], mode="drive")
    assert plan is not None
    assert plan.recommended_alternative is None
    assert len(plan.routes["fastest"].segments) == 85
    assert len(plan.routes["shortest_distance"].segments) == 106

    with TestClient(app) as client:
        resp = client.post(
            "/api/v2/routes/plan",
            json={
                "origin": {"lat": 19.9016, "lon": 75.3118},
                "destination": {"lat": 19.8775, "lon": 75.3575},
                "mode": "drive",
                "scenario": "limited_evidence",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["weather_status"] == "withheld_limited_scenario"
        assert "distinct_routes" in body
        assert "route_dedup_summary" in body
        assert "safety_comparison_available" in body
        assert body["route_dedup_summary"]["total_candidates"] == 4
        assert body["route_dedup_summary"]["distinct_physical_routes"] >= 1
