"""Tests for SafeRoute AI v2.0 Phase 4 — Hazard Trust, Verification Lifecycle & Security."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.auth import AuthenticatedActor, require_authenticated_user, require_moderator_or_admin
from app.main import app
from app.services.hazard_trust import (
    ExpiryPolicy,
    HazardStoreError,
    SQLiteHazardTrustStore,
    build_hazard_evidence_overlay,
)

REF_NOW = datetime(2026, 12, 22, 18, 0, 0, tzinfo=timezone.utc)


def _new_store(tmp_path: Path) -> SQLiteHazardTrustStore:
    return SQLiteHazardTrustStore(tmp_path / "hz_test.sqlite", expiry_policy=ExpiryPolicy(duplicate_radius_m=150.0))


def test_geospatial_duplicate_detection(tmp_path: Path) -> None:
    store = _new_store(tmp_path)
    first = store.create_hazard(
        hazard_type="pothole",
        submitted_by="user-a",
        lat=19.8762,
        lon=75.3282,
        note="Large pothole",
        reference_time=REF_NOW,
    )
    assert first["duplicate_of"] is None

    # ~45m away, same type -> duplicate flagged
    near = store.create_hazard(
        hazard_type="pothole",
        submitted_by="user-b",
        lat=19.8765,
        lon=75.3285,
        reference_time=REF_NOW + timedelta(minutes=10),
    )
    assert near["duplicate_of"] == first["id"]

    # ~1.1km away -> distinct hazard
    far = store.create_hazard(
        hazard_type="pothole",
        submitted_by="user-c",
        lat=19.8862,
        lon=75.3282,
        reference_time=REF_NOW + timedelta(minutes=15),
    )
    assert far["duplicate_of"] is None

    # Different hazard type at exact same spot -> NOT duplicate
    diff_type = store.create_hazard(
        hazard_type="poor_lighting",
        submitted_by="user-d",
        lat=19.8762,
        lon=75.3282,
        reference_time=REF_NOW + timedelta(minutes=20),
    )
    assert diff_type["duplicate_of"] is None


def test_self_confirmation_and_repeat_confirmation_blocked(tmp_path: Path) -> None:
    store = _new_store(tmp_path)
    hz = store.create_hazard(
        hazard_type="pothole",
        submitted_by="reporter-1",
        edge_id="E-101",
        reference_time=REF_NOW,
    )

    with pytest.raises(HazardStoreError) as exc_self:
        store.confirm_or_dispute(hazard_id=hz["id"], user_id="reporter-1", vote="confirm", reference_time=REF_NOW)
    assert exc_self.value.status_code == 403
    assert exc_self.value.code == "SELF_CONFIRMATION_FORBIDDEN"

    # Independent confirmation succeeds and raises trust score
    after = store.confirm_or_dispute(hazard_id=hz["id"], user_id="user-2", vote="confirm", reference_time=REF_NOW)
    assert after["confirm_count"] == 1
    assert after["trust_score"] > hz["trust_score"]

    # Repeated confirmation by same user blocked
    with pytest.raises(HazardStoreError) as exc_dup:
        store.confirm_or_dispute(hazard_id=hz["id"], user_id="user-2", vote="confirm", reference_time=REF_NOW)
    assert exc_dup.value.status_code == 409
    assert exc_dup.value.code == "ALREADY_CONFIRMED"


def test_conflicting_evidence_transitions_to_disputed(tmp_path: Path) -> None:
    store = _new_store(tmp_path)
    hz = store.create_hazard(
        hazard_type="road_surface",
        submitted_by="reporter-1",
        edge_id="E-202",
        reference_time=REF_NOW,
    )
    store.confirm_or_dispute(hazard_id=hz["id"], user_id="u-2", vote="dispute", reference_time=REF_NOW)
    after = store.confirm_or_dispute(hazard_id=hz["id"], user_id="u-3", vote="dispute", reference_time=REF_NOW)
    assert after["status"] == "disputed"
    assert after["dispute_count"] == 2
    assert after["trust_score"] < hz["trust_score"]

    overlay, warnings = build_hazard_evidence_overlay([after], reference_time=REF_NOW)
    assert "E-202" in overlay
    assert overlay["E-202"]["road_surface"].source_id == "src-disputed-hazard"
    assert overlay["E-202"]["road_surface"].quality <= 0.45
    assert warnings == []


def test_expiry_and_invalid_state_transitions(tmp_path: Path) -> None:
    store = _new_store(tmp_path)
    hz = store.create_hazard(
        hazard_type="flooding",
        submitted_by="reporter-1",
        edge_id="E-FLOOD",
        ttl_hours=12,
        reference_time=REF_NOW,
    )
    assert hz["provisional_warning"] is True
    assert hz["verified"] is False
    assert hz["municipality_confirmed"] is False

    # After 13h, flooding auto-expires -> trust 0.0, no routing penalty
    later = REF_NOW + timedelta(hours=13)
    listed = store.list_hazards(status="expired", reference_time=later)
    assert len(listed) == 1 and listed[0]["id"] == hz["id"]
    assert listed[0]["trust_score"] == 0.0
    overlay, warnings = build_hazard_evidence_overlay(listed, reference_time=later)
    assert overlay == {} and warnings == []

    # Terminal 'expired' cannot transition back to 'verified'
    with pytest.raises(HazardStoreError) as exc_exp:
        store.transition_status(
            hazard_id=hz["id"], target_status="verified", reviewer_id="mod-1", reference_time=later
        )
    assert exc_exp.value.status_code == 409
    assert exc_exp.value.code == "INVALID_STATE_TRANSITION"

    # Resolved is also terminal
    hz2 = store.create_hazard(
        hazard_type="pothole", submitted_by="u-1", edge_id="E-POT", reference_time=REF_NOW
    )
    verified = store.transition_status(
        hazard_id=hz2["id"], target_status="verified", reviewer_id="mod-1", reference_time=REF_NOW
    )
    assert verified["status"] == "verified"
    resolved = store.transition_status(
        hazard_id=hz2["id"], target_status="resolved", reviewer_id="mod-1", reference_time=REF_NOW
    )
    assert resolved["status"] == "resolved"
    with pytest.raises(HazardStoreError) as exc_res:
        store.transition_status(
            hazard_id=hz2["id"], target_status="verified", reviewer_id="mod-1", reference_time=REF_NOW
        )
    assert exc_res.value.status_code == 409
    assert len(store.get_audit_log(hz2["id"])) == 3


def test_provisional_warning_vs_ordinary_pending_routing_overlay(tmp_path: Path) -> None:
    store = _new_store(tmp_path)
    urgent = store.create_hazard(
        hazard_type="flooding", submitted_by="u-1", edge_id="E-U", reference_time=REF_NOW
    )
    ordinary = store.create_hazard(
        hazard_type="pothole", submitted_by="u-1", edge_id="E-O", reference_time=REF_NOW
    )
    overlay, warnings = build_hazard_evidence_overlay([urgent, ordinary], reference_time=REF_NOW)

    # Urgent credible pending triggers provisional warning & cautious penalty — NEVER marked verified!
    assert "E-U" in overlay
    assert overlay["E-U"]["weather"].source_id == "src-provisional-hazard"
    assert len(warnings) == 1
    assert warnings[0]["verified"] is False
    assert warnings[0]["provisional"] is True
    assert "unverified" in warnings[0]["message"].lower()
    assert "municipal authorities" in warnings[0]["message"].lower()

    # Ordinary unverified pothole does NOT trigger routing penalty or provisional warning
    assert "E-O" not in overlay


def test_hazards_v2_api_rbac_and_trust_tampering_rejected() -> None:
    with TestClient(app) as client:
        # 1. Unauthenticated creation -> rejected (401 or 503 if auth env unset in test runner)
        unauth = client.post("/api/v2/hazards", json={"type": "pothole", "edge_id": "E-1"})
        assert unauth.status_code in (401, 503)

        # 2. Override auth to normal 'user' role to test RBAC & tampering
        user_actor = AuthenticatedActor(user_id="usr-1", role="user", email="u1@test.local", email_verified=True, auth_method="supabase_jwt")
        app.dependency_overrides[require_authenticated_user] = lambda: user_actor
        try:
            # Client tries to inject trust_score / verified / status -> 422 rejected!
            tamper = client.post(
                "/api/v2/hazards",
                json={"type": "flooding", "edge_id": "E-TAMP", "trust_score": 1.0, "status": "verified"},
            )
            assert tamper.status_code == 422

            created = client.post(
                "/api/v2/hazards",
                json={"type": "flooding", "edge_id": "E-LIVE", "note": "Private contact 99999"},
            )
            assert created.status_code == 201
            hid = created.json()["id"]
            assert created.json()["status"] == "pending"
            assert created.json()["verified"] is False
            assert created.json()["provisional_warning"] is True

            # Public list redacts free-text note and submitted_by
            pub = client.get("/api/v2/hazards")
            assert pub.status_code == 200
            pub_item = next(h for h in pub.json()["hazards"] if h["id"] == hid)
            assert "note" not in pub_item
            assert "submitted_by" not in pub_item
            assert "not integrated with" in pub.json()["disclaimer"].lower()

            # Self-confirmation via API -> 403
            self_conf = client.post(f"/api/v2/hazards/{hid}/confirm", json={"vote": "confirm"})
            assert self_conf.status_code == 403

            # Normal user calling moderator transition -> rejected (401/403/503)
            mod_try = client.post(f"/api/v2/hazards/{hid}/transition", json={"target_status": "verified"})
            assert mod_try.status_code in (401, 403, 503)

            # Now test moderator role transition + route plan provisional warning integration
            mod_actor = AuthenticatedActor(user_id="mod-1", role="moderator", email="m@test.local", email_verified=True, auth_method="supabase_jwt")
            app.dependency_overrides[require_moderator_or_admin] = lambda: mod_actor
            plan_resp = client.post(
                "/api/v2/routes/plan",
                json={
                    "origin": {"lat": 19.9016, "lon": 75.3118},
                    "destination": {"lat": 19.8775, "lon": 75.3575},
                    "mode": "drive",
                },
            )
            assert plan_resp.status_code == 200
            assert len(plan_resp.json()["provisional_warnings"]) >= 1

            ver = client.post(
                f"/api/v2/hazards/{hid}/transition",
                json={"target_status": "verified", "reviewer_note": "Confirmed on site"},
            )
            assert ver.status_code == 200
            assert ver.json()["status"] == "verified"
            assert ver.json()["verified"] is True
        finally:
            app.dependency_overrides.clear()
