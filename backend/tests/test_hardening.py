"""Hardening tests: hazard-specific TTLs (flooding 12h, obstruction 24h, pothole 30d) and Turnstile anti-bot check."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi.testclient import TestClient

from app.main import app


def _hours_between(iso_a: str, iso_b: str) -> float:
    da = datetime.fromisoformat(iso_a.replace("Z", "+00:00"))
    db = datetime.fromisoformat(iso_b.replace("Z", "+00:00"))
    return (db - da).total_seconds() / 3600.0


def test_hazard_specific_ttl_windows():
    with TestClient(app) as client:
        r_flood = client.post(
            "/api/v1/reports",
            json={"type": "flooding", "edge_id": "S-05", "note": "Waterlogging underpass"},
        )
        r_obs = client.post(
            "/api/v1/reports",
            json={"type": "obstruction", "edge_id": "S-06", "note": "Temp barricade"},
        )
        r_pot = client.post(
            "/api/v1/reports",
            json={"type": "pothole", "edge_id": "S-07", "note": "Deep pothole"},
        )
        assert r_flood.status_code == 202
        assert r_obs.status_code == 202
        assert r_pot.status_code == 202

        assert abs(_hours_between(r_flood.json()["created_at"], r_flood.json()["expires_at"]) - 12.0) < 0.1
        assert abs(_hours_between(r_obs.json()["created_at"], r_obs.json()["expires_at"]) - 24.0) < 0.1
        assert abs(_hours_between(r_pot.json()["created_at"], r_pot.json()["expires_at"]) - 720.0) < 0.1


def test_turnstile_blocks_missing_token_when_enabled(monkeypatch):
    monkeypatch.setattr("app.routers.reports.settings", type("S", (), {"turnstile_secret_key": "test-secret"})())
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/reports",
            json={"type": "pothole", "edge_id": "S-09", "note": "No bot token"},
        )
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "BOT_CHECK_REQUIRED"
