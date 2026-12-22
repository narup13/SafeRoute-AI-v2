"""Tests for SafeRoute AI v2.0 Phase 6 — Emergency Accessibility."""

from __future__ import annotations

import networkx as nx
from fastapi.testclient import TestClient

from app.main import app
from app.services.emergency_access import (
    EmergencyAccessibilityService,
    assess_route_emergency_access,
    classify_facility_verification,
)


def _build_facility_graph() -> tuple[nx.MultiDiGraph, list[dict]]:
    g = nx.MultiDiGraph()
    g.add_node("R1", lat=19.8800, lon=75.3100)
    g.add_node("R2", lat=19.8800, lon=75.3200)
    g.add_node("H_NODE", lat=19.8800, lon=75.3300)  # reachable via motorway (drive only!)
    g.add_node("P_NODE", lat=19.8810, lon=75.3200)  # reachable via regular road for all modes
    g.add_node("ISO", lat=19.8950, lon=75.3400)     # disconnected island

    # Route segment
    g.add_edge("R1", "R2", key=0, edge_id="E_ROUTE", length_m=1000.0, travel_min=3.0, access=["drive"], is_closed=False)
    # Motorway connector to hospital (drive ok, walk blocked!)
    g.add_edge("R2", "H_NODE", key=0, edge_id="E_MW", length_m=1500.0, travel_min=2.0, access=["drive"], is_closed=False, osm_tags={"highway": "motorway"})
    # Regular road to police station (one-way FROM R2 TO P_NODE)
    g.add_edge("R2", "P_NODE", key=0, edge_id="E_POL", length_m=600.0, travel_min=2.0, access=["drive"], is_closed=False)

    facilities = [
        {
            "id": "fac-h1",
            "name": "City Hospital",
            "category": "hospital",
            "lat": 19.8800,
            "lon": 75.3300,
            "source_id": "src-verified-health",
            "is_verified": True,
            "observed_at": "2026-12-20T00:00:00+00:00",
        },
        {
            "id": "fac-p1",
            "name": "Central Police Station",
            "category": "police",
            "lat": 19.8810,
            "lon": 75.3200,
            "source_id": "src-osm-unverified",
            "observed_at": "2026-12-20T00:00:00+00:00",
        },
        {
            "id": "fac-a1",
            "name": "Unreachable Help Desk",
            "category": "assistance",
            "lat": 19.8950,
            "lon": 75.3400,
            "source_id": "src-demo-fixture",
            "is_verified": True,  # demo/synthetic source MUST still classify as unverified!
            "observed_at": "2026-12-20T00:00:00+00:00",
        },
    ]
    return g, facilities


def test_verification_distinction_and_no_unverified_open_claims() -> None:
    is_v1, s1 = classify_facility_verification({"source_id": "src-verified-health", "is_verified": True})
    is_v2, s2 = classify_facility_verification({"source_id": "src-demo-fixture", "is_verified": True})
    is_v3, s3 = classify_facility_verification({"source_id": "src-osm"})
    assert (is_v1, s1) == (True, "verified")
    assert (is_v2, s2) == (False, "unverified")
    assert (is_v3, s3) == (False, "unverified")


def test_road_network_distance_mode_access_and_unreachable() -> None:
    g, facs = _build_facility_graph()

    drive_res = assess_route_emergency_access(g, facs, ["R1", "R2"], mode="drive")
    walk_res = assess_route_emergency_access(g, facs, ["R1", "R2"], mode="walk")

    # Drive reaches hospital (via motorway) and police, misses disconnected island
    assert drive_res["reachable_count"] == 2
    assert drive_res["unreachable_count"] == 1
    assert drive_res["verified_count"] == 1
    assert drive_res["unverified_count"] == 2
    assert drive_res["nearest_hospital"]["id"] == "fac-h1"
    assert drive_res["nearest_hospital"]["road_distance_km"] == 1.5
    assert drive_res["nearest_hospital"]["is_verified"] is True
    assert drive_res["nearest_hospital"]["open_status_verified"] is False
    assert drive_res["nearest_police"]["id"] == "fac-p1"
    assert drive_res["nearest_police"]["is_verified"] is False
    assert drive_res["guaranteed_response"] is False
    assert "112" in drive_res["emergency_notice"]

    # Walk CANNOT use motorway -> hospital is unreachable on foot!
    assert walk_res["nearest_hospital"] is None
    assert walk_res["nearest_police"]["id"] == "fac-p1"
    assert walk_res["reachable_count"] == 1
    assert walk_res["unreachable_count"] == 2


def test_empty_facilities_reported_honestly() -> None:
    g, _ = _build_facility_graph()
    res = assess_route_emergency_access(g, [], ["R1", "R2"], mode="drive")
    assert res["accessibility_tier"] == "no_facilities_mapped"
    assert res["reachable_count"] == 0
    assert res["guaranteed_response"] is False


def test_cache_hit_behavior() -> None:
    g, facs = _build_facility_graph()
    svc = EmergencyAccessibilityService(ttl_sec=600)
    r1 = svc.assess(snapshot_id="s1", graph=g, facilities=facs, route_nodes=["R1", "R2"], mode="drive")
    r2 = svc.assess(snapshot_id="s1", graph=g, facilities=facs, route_nodes=["R1", "R2"], mode="drive")
    assert r1["cache_hit"] is False
    assert r2["cache_hit"] is True
    assert r1["reachable_count"] == r2["reachable_count"]


def test_emergency_v2_api_and_v1_sos_preserved() -> None:
    with TestClient(app) as client:
        # Existing v1 SOS/facilities endpoint preserved
        v1 = client.get("/api/v1/facilities")
        assert v1.status_code == 200
        assert "112" in v1.json()["emergency_notice"]

        # Compare route first to get real edge_ids
        plan = client.post(
            "/api/v2/routes/plan",
            json={
                "origin": {"lat": 19.9016, "lon": 75.3118},
                "destination": {"lat": 19.8775, "lon": 75.3575},
                "mode": "drive",
            },
        )
        assert plan.status_code == 200
        edge_ids = plan.json()["routes"][0]["edge_ids"]

        r1 = client.post("/api/v2/emergency/assess", json={"edge_ids": edge_ids, "mode": "drive"})
        assert r1.status_code == 200
        body = r1.json()
        assert body["guaranteed_response"] is False
        assert "112" in body["emergency_notice"]
        assert body["cache_hit"] is False

        r2 = client.post("/api/v2/emergency/assess", json={"edge_ids": edge_ids, "mode": "drive"})
        assert r2.status_code == 200
        assert r2.json()["cache_hit"] is True

        bad = client.post("/api/v2/emergency/assess", json={"edge_ids": [], "coordinates": []})
        assert bad.status_code == 422
