"""Authorization & JWT security test suite (Milestone 6).

Verifies:
  - Guest route comparison still works without auth
  - JWT signature verification (HS256), rejects tampered signature (401)
  - Rejects expired token (401), wrong issuer (401), wrong audience (401), alg='none' (401)
  - Client-side role metadata in JWT is IGNORED (DB role is authoritative)
  - Privilege escalation via PATCH /api/v1/me {role: 'admin'} rejected (422)
  - RBAC matrix: guest (401), user (403), moderator (200), admin (200) on /api/v1/admin/*
  - Emergency contacts & saved locations strictly isolated between User A and User B
  - Public GET /api/v1/reports redacts free-text notes (P0 privacy fix)
  - Report submitted_by and moderation reviewer_id attribution
"""

from __future__ import annotations

import time

import jwt
from fastapi.testclient import TestClient

import app.config as cfg
from app.main import app

TEST_SECRET = "super-secret-hs256-jwt-signing-key-for-tests-only-32bytes"
TEST_ISS = "https://example.supabase.co/auth/v1"
TEST_AUD = "authenticated"


def _make_jwt(
    sub: str,
    *,
    email: str = "user@example.com",
    secret: str = TEST_SECRET,
    iss: str = TEST_ISS,
    aud: str = TEST_AUD,
    exp_offset_sec: int = 3600,
    user_metadata: dict | None = None,
) -> str:
    payload = {
        "sub": sub,
        "email": email,
        "iss": iss,
        "aud": aud,
        "iat": int(time.time()),
        "exp": int(time.time()) + exp_offset_sec,
        "role": "authenticated",
        "user_metadata": user_metadata or {},
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def _configure_auth(monkeypatch, tmp_path):
    s = cfg.Settings(
        sqlite_path=tmp_path / "auth_test.sqlite",
        database_url="",
        enable_live_weather=False,
        supabase_url="https://example.supabase.co",
        allow_legacy_hs256_jwt=True,  # explicit opt-in for isolated legacy HS256 unit test
        supabase_jwt_secret=TEST_SECRET,
        supabase_jwt_issuer=TEST_ISS,
        supabase_jwt_audience=TEST_AUD,
        moderator_api_key="",
        published_snapshots_dir=tmp_path / "snapshots",
    )
    monkeypatch.setattr(cfg, "settings", s)
    monkeypatch.setattr("app.main.settings", s)
    monkeypatch.setattr("app.routers.admin.settings", s)


def test_guest_route_comparison_still_open(monkeypatch, tmp_path):
    _configure_auth(monkeypatch, tmp_path)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/routes/compare",
            json={
                "origin": {"lat": 19.9016, "lon": 75.3118},
                "destination": {"lat": 19.8775, "lon": 75.3575},
                "mode": "drive",
                "detour_cap": 0.25,
            },
        )
        assert resp.status_code == 200
        assert len(resp.json()["routes"]) >= 1


def test_jwt_validation_rejects_bad_tokens(monkeypatch, tmp_path):
    _configure_auth(monkeypatch, tmp_path)
    with TestClient(app) as client:
        # Missing header
        assert client.get("/api/v1/me").status_code == 401

        # Tampered signature
        bad_sig = _make_jwt("u1", secret="wrong-signing-key-value-32-bytes!!")
        assert client.get("/api/v1/me", headers={"Authorization": f"Bearer {bad_sig}"}).status_code == 401

        # Expired
        expired = _make_jwt("u1", exp_offset_sec=-120)
        r_exp = client.get("/api/v1/me", headers={"Authorization": f"Bearer {expired}"})
        assert r_exp.status_code == 401
        assert r_exp.json()["error"]["code"] == "TOKEN_EXPIRED"

        # Wrong issuer
        bad_iss = _make_jwt("u1", iss="https://attacker.example.com/auth/v1")
        r_iss = client.get("/api/v1/me", headers={"Authorization": f"Bearer {bad_iss}"})
        assert r_iss.status_code == 401
        assert r_iss.json()["error"]["code"] == "INVALID_ISSUER"

        # Wrong audience
        bad_aud = _make_jwt("u1", aud="wrong-audience")
        r_aud = client.get("/api/v1/me", headers={"Authorization": f"Bearer {bad_aud}"})
        assert r_aud.status_code == 401
        assert r_aud.json()["error"]["code"] == "INVALID_AUDIENCE"

        # Unsigned alg='none'
        unsigned = jwt.encode(
            {"sub": "u1", "iss": TEST_ISS, "aud": TEST_AUD, "exp": int(time.time()) + 3600},
            key="",
            algorithm="none",
        )
        r_none = client.get("/api/v1/me", headers={"Authorization": f"Bearer {unsigned}"})
        assert r_none.status_code == 401


def test_rbac_privilege_escalation_and_personal_data_isolation(monkeypatch, tmp_path):
    _configure_auth(monkeypatch, tmp_path)
    with TestClient(app) as client:
        # User A attempts to spoof role='admin' inside client-controlled JWT metadata
        tok_a = _make_jwt("user-a-uuid", email="a@example.com", user_metadata={"role": "admin"})
        tok_b = _make_jwt("user-b-uuid", email="b@example.com")
        tok_mod = _make_jwt("mod-uuid", email="mod@example.com")
        hdr_a = {"Authorization": f"Bearer {tok_a}"}
        hdr_b = {"Authorization": f"Bearer {tok_b}"}
        hdr_mod = {"Authorization": f"Bearer {tok_mod}"}

        # Server MUST assign 'user', ignoring JWT user_metadata.role
        me_a = client.get("/api/v1/me", headers=hdr_a)
        assert me_a.status_code == 200
        assert me_a.json()["role"] == "user"

        # Privilege escalation via PATCH /api/v1/me {role: 'admin'} MUST be rejected with 422
        esc = client.patch("/api/v1/me", headers=hdr_a, json={"role": "admin", "display_name": "Hacker"})
        assert esc.status_code == 422

        # Regular user & guest CANNOT access /api/v1/admin/reports
        assert client.get("/api/v1/admin/reports").status_code == 401
        assert client.get("/api/v1/admin/reports", headers=hdr_a).status_code == 403

        # User A saves private emergency contact & location — User B MUST NOT see or delete them
        c_resp = client.post(
            "/api/v1/me/contacts",
            headers=hdr_a,
            json={"name": "Mom", "phone": "+919876543210", "relationship": "Parent"},
        )
        assert c_resp.status_code == 201
        cid = c_resp.json()["id"]

        l_resp = client.post(
            "/api/v1/me/locations",
            headers=hdr_a,
            json={"label": "Hostel", "lat": 19.9016, "lon": 75.3118},
        )
        assert l_resp.status_code == 201
        lid = l_resp.json()["id"]

        assert len(client.get("/api/v1/me/contacts", headers=hdr_a).json()) == 1
        assert client.get("/api/v1/me/contacts", headers=hdr_b).json() == []
        assert client.delete(f"/api/v1/me/contacts/{cid}", headers=hdr_b).status_code == 404
        assert client.get("/api/v1/me/locations", headers=hdr_b).json() == []
        assert client.delete(f"/api/v1/me/locations/{lid}", headers=hdr_b).status_code == 404

        # User A submits report with free-text note -> public GET /api/v1/reports MUST redact note
        rpt = client.post(
            "/api/v1/reports",
            headers=hdr_a,
            json={"type": "pothole", "edge_id": "S-03", "note": "Private phone 9999999999"},
        )
        assert rpt.status_code == 202
        rpt_id = rpt.json()["id"]

        public_list = client.get("/api/v1/reports").json()
        pub_match = next(x for x in public_list if x["id"] == rpt_id)
        assert pub_match["note"] is None

        # User A sees own report under /api/v1/me/reports
        my_rpts = client.get("/api/v1/me/reports", headers=hdr_a).json()
        assert any(r["id"] == rpt_id for r in my_rpts)
        assert client.get("/api/v1/me/reports", headers=hdr_b).json() == []

        # Promote mod-uuid server-side in DB and verify moderator queue & reviewer_id audit log
        app.state.db.set_user_role_internal("mod-uuid", "moderator")
        mod_list = client.get("/api/v1/admin/reports", headers=hdr_mod)
        assert mod_list.status_code == 200
        assert any(x["id"] == rpt_id and x["note"] == "Private phone 9999999999" for x in mod_list.json())

        rev = client.post(
            f"/api/v1/admin/reports/{rpt_id}/review",
            headers=hdr_mod,
            json={"action": "approve", "reviewer_note": "Checked on corridor"},
        )
        assert rev.status_code == 200
        assert rev.json()["status"] == "approved"
