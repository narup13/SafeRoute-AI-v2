"""Phase 2 tests: fail-closed moderator auth, review lifecycle, pending-filter regression, and snapshot publishing."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

import app.config as cfg
from app.main import app


def test_admin_endpoints_fail_closed_when_key_unset(monkeypatch, tmp_path: Path):
    s = cfg.Settings(
        sqlite_path=tmp_path / "p2_closed.sqlite",
        database_url="",
        enable_live_weather=False,
        moderator_api_key="",
        supabase_url="",
        supabase_jwt_secret="",
    )
    monkeypatch.setattr(cfg, "settings", s)
    monkeypatch.setattr("app.main.settings", s)
    with TestClient(app) as client:
        resp = client.get("/api/v1/admin/reports")
        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == "MODERATOR_AUTH_NOT_CONFIGURED"


def test_moderation_lifecycle_and_snapshot_publish(monkeypatch, tmp_path: Path):
    test_token = "test-secret-moderator-token-xyz"
    s = cfg.Settings(
        sqlite_path=tmp_path / "p2_mod.sqlite",
        database_url="",
        enable_live_weather=False,
        enable_break_glass_key=True,
        moderator_api_key=test_token,
        supabase_url="",
        supabase_jwt_secret="",
        published_snapshots_dir=tmp_path / "snapshots",
    )
    monkeypatch.setattr(cfg, "settings", s)
    monkeypatch.setattr("app.main.settings", s)
    monkeypatch.setattr("app.routers.admin.settings", s)

    with TestClient(app) as client:
        # 1. Bad/missing auth rejected
        assert client.get("/api/v1/admin/reports").status_code == 401
        assert (
            client.get(
                "/api/v1/admin/reports", headers={"Authorization": "Bearer wrong-token"}
            ).status_code
            == 403
        )

        # 2. Submit two hazard reports (one to approve, one to reject)
        r_ok = client.post(
            "/api/v1/reports",
            json={"type": "pothole", "edge_id": "S-02", "note": "Verified deep pothole"},
        )
        r_bad = client.post(
            "/api/v1/reports",
            json={"type": "obstruction", "edge_id": "S-04", "note": "False alarm spam"},
        )
        assert r_ok.status_code == 202 and r_bad.status_code == 202
        ok_id = r_ok.json()["id"]
        bad_id = r_bad.json()["id"]

        auth = {"Authorization": f"Bearer {test_token}"}

        # 3. Approve first, reject second
        rev_ok = client.post(
            f"/api/v1/admin/reports/{ok_id}/review",
            headers=auth,
            json={"action": "approve", "reviewer_note": "Confirmed on site", "expires_days": 14},
        )
        assert rev_ok.status_code == 200
        assert rev_ok.json()["status"] == "approved"

        rev_bad = client.post(
            f"/api/v1/admin/reports/{bad_id}/review",
            headers=auth,
            json={"action": "reject", "reviewer_note": "No obstruction found"},
        )
        assert rev_bad.status_code == 200
        assert rev_bad.json()["status"] == "rejected"

        # 4. Regression test: GET /api/v1/reports must ONLY return pending_review items
        pending_list = client.get("/api/v1/reports").json()
        pending_ids = {item["id"] for item in pending_list}
        assert ok_id not in pending_ids
        assert bad_id not in pending_ids

        # 5. Publish versioned snapshot merging ONLY approved active reports
        pub = client.post("/api/v1/admin/snapshots/publish", headers=auth)
        assert pub.status_code == 200
        pub_body = pub.json()
        assert pub_body["verified_reports_merged"] >= 1
        assert Path(pub_body["output_path"]).exists()
        assert "-ver-" in pub_body["snapshot_id"]

        # Live health reflects the newly published snapshot version
        health = client.get("/api/v1/health").json()
        assert health["snapshot"]["id"] == pub_body["snapshot_id"]
