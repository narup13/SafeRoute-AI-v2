"""Phase 1 tests: weather hazard mapping, mode-specific weights, geocode endpoint, and multi-mode routing."""

from __future__ import annotations

import math

from fastapi.testclient import TestClient

from app.main import app
from app.risk.carre import MODE_FACTOR_WEIGHTS
from app.services.geocode_service import GeocodeService
from app.services.weather_service import compute_weather_hazard


def test_all_mode_weights_sum_to_one():
    for mode, weights in MODE_FACTOR_WEIGHTS.items():
        assert math.isclose(sum(weights.values()), 1.0, rel_tol=1e-9), f"{mode} weights != 1.0"


def test_weather_hazard_mapping_monotonic():
    clear, _ = compute_weather_hazard(0, precipitation_mm=0.0, visibility_m=10000, wind_kmh=5)
    rain, _ = compute_weather_hazard(63, precipitation_mm=6.0, visibility_m=2000, wind_kmh=22)
    storm, _ = compute_weather_hazard(95, precipitation_mm=15.0, visibility_m=400, wind_kmh=55)
    assert clear < rain < storm
    assert 0.0 <= clear <= 1.0 and 0.0 <= storm <= 1.0


def test_geocode_local_landmarks_offline():
    svc = GeocodeService(
        min_lat=19.84, max_lat=19.915, min_lon=75.295, max_lon=75.39, enabled=False
    )
    hits = svc.search(
        "kranti",
        landmarks=[
            {"id": "lm_1", "name": "Kranti Chowk", "short_label": "Kranti", "lat": 19.8762, "lon": 75.3282, "description": "Central"},
            {"id": "lm_2", "name": "Railway Station", "short_label": "Station", "lat": 19.8615, "lon": 75.3110, "description": "West"},
        ],
    )
    assert len(hits) == 1
    assert hits[0].name == "Kranti Chowk"
    assert hits[0].source == "landmark"


def test_multimode_compare_and_weather_endpoint():
    with TestClient(app) as client:
        # Weather endpoint must always respond cleanly (live, stale, or unavailable fallback)
        w = client.get("/api/v1/weather/current")
        assert w.status_code == 200
        assert w.json()["status"] in ("live", "stale", "unavailable")

        # Geocode endpoint returns local landmark hits
        g = client.get("/api/v1/geocode", params={"q": "Campus"})
        assert g.status_code == 200
        assert len(g.json()["results"]) >= 1

        # Compare drive vs two_wheeler vs walk
        base = {
            "origin": {"lat": 19.9016, "lon": 75.3118},
            "destination": {"lat": 19.8775, "lon": 75.3575},
            "detour_cap": 0.25,
        }
        drive = client.post("/api/v1/routes/compare", json={**base, "mode": "drive"})
        two_w = client.post("/api/v1/routes/compare", json={**base, "mode": "two_wheeler"})
        walk = client.post("/api/v1/routes/compare", json={**base, "mode": "walk"})
        assert drive.status_code == 200
        assert two_w.status_code == 200
        assert walk.status_code == 200

        # Walking must take meaningfully longer than driving for the same corridor
        assert walk.json()["routes"][0]["travel_min"] > drive.json()["routes"][0]["travel_min"] * 3.0
        # Beta modes carry explicit provisional warning
        assert any("two_wheeler" in msg for msg in two_w.json()["warnings"])
        assert any("walk" in msg for msg in walk.json()["warnings"])
