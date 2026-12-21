"""Integration tests for FastAPI contracts, error states, and P1 endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_health_endpoint():
    with TestClient(app) as client:
        resp = client.get("/api/v1/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["graph_ready"] is True
        assert body["node_count"] >= 15
        assert body["edge_count"] >= 40
        assert body["data_mode"] == "demo"


def test_compare_routes_normal_and_limited_evidence():
    with TestClient(app) as client:
        payload = {
            "origin": {"lat": 19.9016, "lon": 75.3118},  # Campus gate
            "destination": {"lat": 19.8775, "lon": 75.3575},  # CIDCO Bus Stand
            "mode": "drive",
            "detour_cap": 0.25,
            "scenario": "default",
        }
        resp = client.post("/api/v1/routes/compare", json=payload)
        assert resp.status_code == 200
        body = resp.json()
        assert body["is_synthetic"] is True
        assert body["data_mode"] == "demo"
        assert len(body["routes"]) >= 1
        for route in body["routes"]:
            assert route["geometry"]["type"] == "LineString"
            assert len(route["geometry"]["coordinates"]) >= 2
            assert 0.0 <= route["score"] <= 100.0
            assert 0.0 <= route["confidence"] <= 100.0

        # Limited evidence scenario MUST suppress lower-risk badge (confidence < 60)
        payload["scenario"] = "limited_evidence"
        resp_lim = client.post("/api/v1/routes/compare", json=payload)
        assert resp_lim.status_code == 200
        lim_body = resp_lim.json()
        assert lim_body["comparison"]["lower_risk_recommended"] is False
        assert lim_body["comparison"]["badge_suppressed"] is True
        assert lim_body["routes"][0]["confidence"] < 60.0
        assert lim_body["routes"][0]["risk_estimate_uncertain"] is True


def test_out_of_pilot_area_returns_422():
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/routes/compare",
            json={
                "origin": {"lat": 19.0760, "lon": 72.8777},  # Mumbai (outside pilot)
                "destination": {"lat": 19.8775, "lon": 75.3575},
                "mode": "drive",
                "detour_cap": 0.25,
            },
        )
        assert resp.status_code == 422
        assert resp.json()["error"]["code"] == "OUT_OF_PILOT_AREA"


def test_data_status_and_p1_facilities_and_reports():
    with TestClient(app) as client:
        status_resp = client.get("/api/v1/data/status")
        assert status_resp.status_code == 200
        st = status_resp.json()
        assert st["is_synthetic"] is True
        assert len(st["factors"]) == 4
        assert len(st["sources"]) >= 4

        fac_resp = client.get("/api/v1/facilities")
        assert fac_resp.status_code == 200
        fac = fac_resp.json()
        assert len(fac["facilities"]) >= 4
        assert all(f["availability_status"] == "unverified" for f in fac["facilities"])

        rpt_resp = client.post(
            "/api/v1/reports",
            json={
                "type": "pothole",
                "edge_id": "S-01",
                "location": {"lat": 19.898, "lon": 75.313},
                "note": "Demo test report — pending moderation.",
            },
        )
        assert rpt_resp.status_code == 202
        rpt = rpt_resp.json()
        assert rpt["status"] == "pending_review"
