"""Deterministic tests for SafeRoute AI v2.0 Phase 5 — Arrival-Time Risk Assessment.

All unit & API tests use clearly labelled synthetic forecast fixtures (`is_fixture=True`)
so results are 100% deterministic. Live Open-Meteo integration is verified separately.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import networkx as nx
from fastapi.testclient import TestClient

from app.main import app
from app.services.arrival_risk import (
    FixtureForecastService,
    ForecastGrid,
    HourlyForecastSlot,
    OpenMeteoForecastService,
    WeatherHeuristicConfig,
    compare_departure_times,
    compute_arrival_weather_risk,
    plan_time_dependent_route,
)

REF_NOW = datetime(2026, 12, 22, 12, 0, 0, tzinfo=timezone.utc)


def _fixture_grid() -> ForecastGrid:
    """Clearly labelled synthetic hourly forecast fixture: clear at 12:00, heavy rain at 14:00."""
    slots = (
        HourlyForecastSlot(
            valid_time=(REF_NOW).isoformat(),
            precipitation_mm=0.0,
            precipitation_probability=5.0,
            visibility_m=10000.0,
            wind_speed_kmh=8.0,
            weather_code=0,
            temperature_c=24.0,
            is_fixture=True,
        ),
        HourlyForecastSlot(
            valid_time=(REF_NOW + timedelta(hours=1)).isoformat(),
            precipitation_mm=2.5,
            precipitation_probability=60.0,
            visibility_m=3000.0,
            wind_speed_kmh=22.0,
            weather_code=61,
            temperature_c=22.0,
            is_fixture=True,
        ),
        HourlyForecastSlot(
            valid_time=(REF_NOW + timedelta(hours=2)).isoformat(),
            precipitation_mm=18.0,
            precipitation_probability=95.0,
            visibility_m=400.0,
            wind_speed_kmh=48.0,
            weather_code=65,
            temperature_c=20.0,
            is_fixture=True,
        ),
        HourlyForecastSlot(
            valid_time=(REF_NOW + timedelta(hours=12)).isoformat(),
            precipitation_mm=0.0,
            precipitation_probability=10.0,
            visibility_m=9000.0,
            wind_speed_kmh=10.0,
            weather_code=1,
            temperature_c=19.0,
            is_fixture=True,
        ),
    )
    return ForecastGrid(
        lat=19.88,
        lon=75.33,
        fetched_at=REF_NOW.isoformat(),
        source_status="fixture",
        resolution="hourly",
        slots=slots,
        is_fixture=True,
    )


def test_heavy_rain_increases_hazard_but_never_infers_flooding_or_ml() -> None:
    grid = _fixture_grid()
    clear = compute_arrival_weather_risk(grid, REF_NOW, reference_time=REF_NOW)
    storm = compute_arrival_weather_risk(grid, REF_NOW + timedelta(hours=2), reference_time=REF_NOW)

    assert clear.weather_hazard < storm.weather_hazard
    assert storm.weather_hazard >= 0.85
    assert storm.flood_inferred is False
    assert storm.is_ml_model is False
    assert storm.is_fixture is True
    assert any("flooding" in msg.lower() for msg in storm.limitations)
    assert any("fixture" in msg.lower() for msg in storm.limitations)


def test_lead_time_uncertainty_and_out_of_horizon_fallback() -> None:
    grid = _fixture_grid()
    q_now = compute_arrival_weather_risk(grid, REF_NOW, reference_time=REF_NOW)
    q_12h = compute_arrival_weather_risk(grid, REF_NOW + timedelta(hours=12), reference_time=REF_NOW)
    assert q_now.quality > q_12h.quality
    assert q_now.uncertainty < q_12h.uncertainty

    # Out of horizon (>90 min away from any slot) -> neutral prior 0.50, NOT zero!
    oob = compute_arrival_weather_risk(grid, REF_NOW + timedelta(hours=36), reference_time=REF_NOW)
    assert oob.source_status == "out_of_horizon"
    assert oob.weather_hazard == 0.50
    assert oob.quality == 0.0
    assert oob.uncertainty == 1.0


def test_provider_outage_returns_unavailable_or_degraded_stale_cache() -> None:
    svc = OpenMeteoForecastService(ttl_sec=60, enabled=True)
    with patch("app.services.arrival_risk.httpx.Client.get", side_effect=RuntimeError("network down")):
        unavail = svc.get_grid(19.88, 75.33)
        assert unavail.source_status == "unavailable"
        assert unavail.slots == ()
        ar = compute_arrival_weather_risk(unavail, REF_NOW, reference_time=REF_NOW)
        assert ar.weather_hazard == 0.50  # neutral prior, NEVER zero!
        assert ar.quality == 0.0

    # Prime cache with fixture, then simulate outage -> degraded stale status
    svc._cache[svc._cell_key(19.88, 75.33)] = (0.0, _fixture_grid())
    svc._fail_mono.clear()
    with patch("app.services.arrival_risk.httpx.Client.get", side_effect=RuntimeError("502 bad gateway")):
        stale = svc.get_grid(19.88, 75.33, force_refresh=True)
        assert stale.source_status == "stale"
        assert len(stale.slots) == 4
        ar_stale = compute_arrival_weather_risk(stale, REF_NOW, reference_time=REF_NOW)
        ar_fresh = compute_arrival_weather_risk(_fixture_grid(), REF_NOW, reference_time=REF_NOW)
        assert ar_stale.quality < ar_fresh.quality


def test_compare_departure_times_and_segment_arrival_accumulation() -> None:
    g = nx.MultiDiGraph()
    g.add_node("A", lat=19.88, lon=75.31)
    g.add_node("B", lat=19.88, lon=75.32)
    g.add_node("C", lat=19.88, lon=75.34)
    g.add_edge("A", "B", key=0, edge_id="E1", name="Seg 1", length_m=2000.0, travel_min=20.0, access=["drive"], is_closed=False)
    g.add_edge("B", "C", key=0, edge_id="E2", name="Seg 2", length_m=3000.0, travel_min=30.0, access=["drive"], is_closed=False)

    svc = FixtureForecastService(_fixture_grid())
    comparisons = compare_departure_times(
        g,
        "A",
        "C",
        [REF_NOW, REF_NOW + timedelta(hours=2)],
        svc,
        mode="drive",
        config=WeatherHeuristicConfig(),
        reference_time=REF_NOW,
    )
    assert len(comparisons) == 2
    clear_trip, storm_trip = comparisons[0], comparisons[1]
    assert clear_trip["avg_weather_hazard"] < storm_trip["avg_weather_hazard"]
    assert storm_trip["hazard_delta_vs_first"] > 0.5
    assert clear_trip["flood_inferred"] is False
    assert clear_trip["is_ml_model"] is False
    # Verify segment arrival time strictly advances along the route
    t1 = datetime.fromisoformat(clear_trip["segments"][0]["arrival_time"])
    t2 = datetime.fromisoformat(clear_trip["segments"][1]["arrival_time"])
    assert t2 > t1


def test_arrival_v2_api_endpoints_with_fixture_service() -> None:
    with TestClient(app) as client:
        orig_svc = app.state.forecast_service
        app.state.forecast_service = FixtureForecastService(_fixture_grid())
        try:
            assess = client.post(
                "/api/v2/arrival/assess",
                json={
                    "origin": {"lat": 19.9016, "lon": 75.3118},
                    "destination": {"lat": 19.8775, "lon": 75.3575},
                    "mode": "drive",
                    "departure_time": REF_NOW.isoformat(),
                },
            )
            assert assess.status_code == 200
            ab = assess.json()
            assert ab["algorithm"] == "time_dependent_dijkstra"
            assert ab["flood_inferred"] is False
            assert ab["is_ml_model"] is False
            assert ab["is_fixture"] is True
            assert "disclaimer" in ab

            cmp_resp = client.post(
                "/api/v2/arrival/compare-departures",
                json={
                    "origin": {"lat": 19.9016, "lon": 75.3118},
                    "destination": {"lat": 19.8775, "lon": 75.3575},
                    "mode": "two_wheeler",
                    "departure_times": [
                        REF_NOW.isoformat(),
                        (REF_NOW + timedelta(hours=2)).isoformat(),
                    ],
                },
            )
            assert cmp_resp.status_code == 200
            cb = cmp_resp.json()
            assert len(cb["comparisons"]) == 2
            assert cb["comparisons"][1]["avg_weather_hazard"] > cb["comparisons"][0]["avg_weather_hazard"]
        finally:
            app.state.forecast_service = orig_svc
