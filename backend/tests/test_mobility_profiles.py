"""Tests for SafeRoute AI v2.0 Phase 3 — Personalized Mobility Risk Profiles."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import networkx as nx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.risk.carre import FactorEvidence
from app.risk.mobility_profiles import (
    MobilityProfile,
    get_mobility_profile,
    list_mobility_profiles,
)
from app.routing.risk_router import (
    RiskCostConfig,
    explain_mode_differences,
    is_edge_accessible,
    plan_risk_aware_routes,
)

REF_NOW = datetime(2026, 12, 22, 21, 0, 0, tzinfo=timezone.utc)


def _ev_map(acc: float, surf: float, light: float, weather: float = 0.2) -> dict[str, FactorEvidence]:
    ts = (REF_NOW - timedelta(minutes=10)).isoformat()
    exp = (REF_NOW + timedelta(hours=2)).isoformat()
    return {
        "accident_history": FactorEvidence("accident_history", acc, 0.9, observed_at=ts, expires_at=exp, is_synthetic=False, source_id="src-official"),
        "road_surface": FactorEvidence("road_surface", surf, 0.9, observed_at=ts, expires_at=exp, is_synthetic=False, source_id="src-audit"),
        "lighting": FactorEvidence("lighting", light, 0.9, observed_at=ts, expires_at=exp, is_synthetic=False, source_id="src-osm"),
        "weather": FactorEvidence("weather", weather, 0.85, observed_at=ts, expires_at=exp, is_synthetic=False, source_id="src-open-meteo"),
    }


def test_default_profiles_sum_to_one_and_marked_unvalidated() -> None:
    profiles = list_mobility_profiles()
    assert {p["mode"] for p in profiles} == {"drive", "two_wheeler", "walk"}
    for p in profiles:
        assert abs(sum(p["factor_weights"].values()) - 1.0) < 1e-3
        assert p["is_calibrated"] is False
        assert "unvalidated" in p["assumption_note"].lower()
        assert all(v >= 0 for v in p["multipliers"].values())


def test_profile_validation_rejects_bad_weights_and_multipliers() -> None:
    with pytest.raises(ValueError):
        get_mobility_profile(
            "drive",
            factor_weights_override={
                "accident_history": 0.5,
                "road_surface": 0.5,
                "lighting": 0.5,
                "weather": 0.0,
            },
        )
    with pytest.raises(ValueError):
        get_mobility_profile("two_wheeler", factor_weights_override={"accident_history": 1.0})

    with pytest.raises(ValueError):
        MobilityProfile(
            mode="walk",
            label="Bad",
            short_label="Bad",
            description="Bad",
            factor_weights={"accident_history": 0.25, "road_surface": 0.25, "lighting": 0.25, "weather": 0.25},
            surface_penalty_multiplier=-0.5,
            lighting_night_multiplier=1.0,
            weather_penalty_multiplier=1.0,
            speed_multiplier_on_drive_graph=1.0,
            forbidden_highways=frozenset(),
            requires_motor_vehicle_override_for=frozenset(),
            default_alpha_balanced=1.0,
            default_beta_balanced=0.2,
            default_alpha_lower_risk=2.0,
            default_beta_lower_risk=0.4,
            assumption_note="bad",
        )


def test_different_modes_recommend_different_routes_from_actual_conditions() -> None:
    """Car, Motorcycle, and Pedestrian MUST pick distinct optimal corridors at night when justified."""
    g = nx.MultiDiGraph()
    g.add_node("S", lat=19.8800, lon=75.3100)
    g.add_node("T", lat=19.8800, lon=75.3300)

    # Identical travel time & length so risk profile + multipliers cleanly govern choice
    g.add_edge("S", "T", key=0, edge_id="E_SMOOTH_DARK", name="Smooth Dark Road", length_m=1500.0, travel_min=6.0, access=["drive"], is_closed=False)
    g.add_edge("S", "T", key=1, edge_id="E_ROUGH_LIT", name="Rough Lit Road", length_m=1500.0, travel_min=6.0, access=["drive"], is_closed=False)
    g.add_edge("S", "T", key=2, edge_id="E_LOW_CRASH", name="Low-Crash Mixed Road", length_m=1500.0, travel_min=6.0, access=["drive"], is_closed=False)

    ev = {
        # Best for motorcycle (smooth surface, even if dark & moderate crash history)
        "E_SMOOTH_DARK": _ev_map(acc=0.65, surf=0.02, light=0.90),
        # Best for pedestrian at night (well lit, even if rough surface & moderate crash history)
        "E_ROUGH_LIT": _ev_map(acc=0.65, surf=0.95, light=0.02),
        # Best for car (very low historical crash risk, moderate surface/lighting)
        "E_LOW_CRASH": _ev_map(acc=0.02, surf=0.58, light=0.62),
    }

    cfg = RiskCostConfig(alpha_balanced=2.0, beta_balanced=0.2, alpha_lower_risk=5.0, beta_lower_risk=0.4)
    plans = {
        m: plan_risk_aware_routes(
            g, ev, "S", "T", mode=m, nighttime=True, cost_config=cfg, reference_time=REF_NOW
        )
        for m in ("drive", "two_wheeler", "walk")
    }

    car_edge = plans["drive"].routes["lower_estimated_risk"].segments[0].edge_id
    moto_edge = plans["two_wheeler"].routes["lower_estimated_risk"].segments[0].edge_id
    walk_edge = plans["walk"].routes["lower_estimated_risk"].segments[0].edge_id

    assert car_edge == "E_LOW_CRASH"
    assert moto_edge == "E_SMOOTH_DARK"
    assert walk_edge == "E_ROUGH_LIT"

    explanations = explain_mode_differences(plans, ev)
    by_mode = {e["mode"]: e for e in explanations}
    assert set(by_mode["drive"]["differs_from"]) == {"two_wheeler", "walk"}
    assert "accident history" in by_mode["drive"]["primary_reason"].lower()
    assert "road surface" in by_mode["two_wheeler"]["primary_reason"].lower()
    assert "lighting" in by_mode["walk"]["primary_reason"].lower()


def test_mode_specific_road_access_constraints() -> None:
    assert is_edge_accessible({"access": ["drive"], "osm_tags": {"highway": "trunk"}}, "walk") is False
    assert is_edge_accessible({"access": ["drive"], "osm_tags": {"highway": "trunk"}}, "drive") is True
    assert is_edge_accessible({"access": ["drive"], "osm_tags": {"highway": "cycleway"}}, "drive") is False
    assert is_edge_accessible({"access": ["drive"], "osm_tags": {"highway": "steps"}}, "two_wheeler") is False
    assert is_edge_accessible(
        {"access": ["drive"], "osm_tags": {"highway": "pedestrian", "motor_vehicle": "yes"}},
        "drive",
    ) is True


def test_phase3_profiles_and_compare_modes_api() -> None:
    with TestClient(app) as client:
        prof_resp = client.get("/api/v2/routes/profiles")
        assert prof_resp.status_code == 200
        pdata = prof_resp.json()
        assert len(pdata["profiles"]) == 3
        assert all(p["is_calibrated"] is False for p in pdata["profiles"])

        req = {
            "origin": {"lat": 19.9016, "lon": 75.3118},
            "destination": {"lat": 19.8775, "lon": 75.3575},
            "mode": "two_wheeler",
            "detour_cap": 0.25,
            "compare_modes": True,
        }
        plan_resp = client.post("/api/v2/routes/plan", json=req)
        assert plan_resp.status_code == 200
        body = plan_resp.json()
        assert body["mode_profile"]["mode"] == "two_wheeler"
        assert body["mode_profile"]["is_calibrated"] is False
        assert isinstance(body["mode_explanations"], list)
        assert {e["mode"] for e in body["mode_explanations"]} == {"drive", "two_wheeler", "walk"}

        # Custom valid override accepted
        ov_ok = client.post(
            "/api/v2/routes/plan",
            json={
                **req,
                "compare_modes": False,
                "profile_weights": {
                    "accident_history": 0.10,
                    "road_surface": 0.50,
                    "lighting": 0.20,
                    "weather": 0.20,
                },
            },
        )
        assert ov_ok.status_code == 200
        assert ov_ok.json()["mode_profile"]["factor_weights"]["road_surface"] == 0.50

        # Invalid weight override rejected with 422
        ov_bad = client.post(
            "/api/v2/routes/plan",
            json={
                **req,
                "profile_weights": {
                    "accident_history": 0.90,
                    "road_surface": 0.90,
                    "lighting": 0.0,
                    "weather": 0.0,
                },
            },
        )
        assert ov_bad.status_code == 422

        # Dedicated compare-modes endpoint
        cm = client.post(
            "/api/v2/routes/compare-modes",
            json={
                "origin": req["origin"],
                "destination": req["destination"],
                "detour_cap": 0.25,
            },
        )
        assert cm.status_code == 200
        assert len(cm.json()["modes"]) == 3
