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


def test_hazards_v2_api_blocks_server_field_tampering_and_admin_reads() -> None:
    with TestClient(app) as client:
        unauth_conf = client.post("/api/v2/hazards/hz-fake/confirm", json={"vote": "confirm"})
        assert unauth_conf.status_code in (401, 503)

        user_actor = AuthenticatedActor(
            user_id="usr-tamper",
            role="user",
            email="u@test.local",
            email_verified=True,
            auth_method="supabase_jwt",
        )
        app.dependency_overrides[require_authenticated_user] = lambda: user_actor
        try:
            for bad_payload in (
                {"type": "pothole", "edge_id": "E-1", "source_type": "imported_dataset"},
                {"type": "pothole", "edge_id": "E-1", "provisional_warning": True},
                {"type": "pothole", "edge_id": "E-1", "confirm_count": 99},
                {"type": "pothole", "edge_id": "E-1", "dispute_count": 5},
                {"type": "pothole", "edge_id": "E-1", "reviewer_id": "admin-1"},
                {"type": "pothole", "edge_id": "E-1", "reviewer_note": "self-approved"},
                {"type": "pothole", "edge_id": "E-1", "duplicate_of": "hz-other"},
            ):
                resp = client.post("/api/v2/hazards", json=bad_payload)
                assert resp.status_code == 422, f"Expected 422 for payload {bad_payload}, got {resp.status_code}"

            admin_queue = client.get("/api/v2/hazards/admin/queue")
            assert admin_queue.status_code in (401, 403, 503)

            admin_audit = client.get("/api/v2/hazards/admin/hz-fake/audit")
            assert admin_audit.status_code in (401, 403, 503)
        finally:
            app.dependency_overrides.clear()


def test_migration_004_security_hardening_contract() -> None:
    import re

    root = Path(__file__).resolve().parents[2]
    sql_path = root / "backend" / "migrations" / "004_hazard_trust_and_verification.sql"
    rb_path = root / "backend" / "migrations" / "004_hazard_trust_and_verification_rollback.sql"
    sql = sql_path.read_text(encoding="utf-8")
    rb_sql = rb_path.read_text(encoding="utf-8")

    # Transactional execution & prerequisite/schema guards
    assert re.search(r"^\s*BEGIN\s*;", sql, re.MULTILINE)
    assert re.search(r"^\s*COMMIT\s*;", sql, re.MULTILINE)
    assert "SET LOCAL search_path = public, extensions, pg_temp;" in sql
    assert "public.user_profiles" in sql and "public.has_role(text[])" in sql
    assert "Incompatible existing public.hazard_reports_v2 schema" in sql
    assert "Incompatible existing public.hazard_confirmations schema" in sql
    assert "Incompatible existing public.hazard_audit_log schema" in sql

    # Every CREATE POLICY has a matching DROP POLICY IF EXISTS (safe repeatability)
    created_policies = re.findall(r"CREATE POLICY\s+(\w+)\s+ON\s+public\.(\w+)", sql)
    assert len(created_policies) == 6
    for pol_name, tbl_name in created_policies:
        assert f"DROP POLICY IF EXISTS {pol_name} ON public.{tbl_name};" in sql

    # Direct base-table access revoked from PUBLIC, anon, authenticated
    for tbl in ("hazard_reports_v2", "hazard_confirmations", "hazard_audit_log"):
        assert f"REVOKE ALL ON TABLE public.{tbl} FROM PUBLIC, anon, authenticated;" in sql

    # Sanitized public view omits private fields and uses security_barrier
    view_match = re.search(
        r"CREATE OR REPLACE VIEW public\.hazard_reports_v2_public(.*?);",
        sql,
        re.DOTALL,
    )
    assert view_match is not None
    view_body = view_match.group(1)
    assert "security_barrier = true" in view_body
    for private_col in ("note", "submitted_by", "reviewer_id", "reviewer_note"):
        assert re.search(rf"\b{private_col}\b", view_body) is None

    # SECURITY DEFINER helper prevents RLS visibility bypass & handles anonymized NULL safely
    assert "FUNCTION public.is_active_independent_hazard" in sql
    assert "SECURITY DEFINER" in sql
    assert "IS DISTINCT FROM p_user_id" in sql
    assert "expires_at > now()" in sql

    # Retention & unique constraints
    assert "REFERENCES public.hazard_reports_v2(id) ON DELETE RESTRICT" in sql
    assert "submitted_by        UUID REFERENCES auth.users(id) ON DELETE SET NULL" in sql
    assert "user_id     UUID REFERENCES auth.users(id) ON DELETE SET NULL" in sql
    assert "UNIQUE (hazard_id, user_id)" in sql
    assert "trg_prevent_hazard_audit_mutation" in sql
    assert "trg_enforce_hazard_v2_integrity" in sql
    assert "trg_enforce_independent_hazard_confirmation" in sql

    # Rollback script cleans up view, triggers, functions, and tables
    assert "DROP VIEW IF EXISTS public.hazard_reports_v2_public;" in rb_sql
    assert "DROP FUNCTION IF EXISTS public.is_active_independent_hazard(TEXT, UUID);" in rb_sql


def test_postgres_hazard_store_compatibility_and_security() -> None:
    from unittest.mock import MagicMock, patch

    from app.services.hazard_trust import PostgresHazardTrustStore

    now_utc = REF_NOW
    sample_row = {
        "id": "hz-pg1",
        "type": "pothole",
        "edge_id": None,
        "lat": 19.8762,
        "lon": 75.3282,
        "note": "Private reporter note",
        "source_type": "authenticated_user",
        "severity": 0.78,
        "status": "pending",
        "trust_score": 0.36,
        "provisional_warning": False,
        "confirm_count": 0,
        "dispute_count": 0,
        "duplicate_of": None,
        "submitted_by": "11111111-1111-1111-1111-111111111111",
        "created_at": now_utc,
        "expires_at": now_utc + timedelta(days=30),
        "updated_at": now_utc,
        "reviewer_id": None,
        "reviewer_note": None,
        "reviewed_at": None,
    }

    executed: list[tuple[str, tuple]] = []

    def _make_conn(fetchone_seq, fetchall_seq=None):
        conn = MagicMock()
        conn.__enter__.return_value = conn
        fa_iter = iter(fetchall_seq or [])
        fo_iter = iter(fetchone_seq)

        def _exec(sql, params=()):
            executed.append((sql, tuple(params) if params else ()))
            cur = MagicMock()
            cur.fetchall.side_effect = lambda: next(fa_iter, [])
            cur.fetchone.side_effect = lambda: next(fo_iter, None)
            return cur

        conn.execute.side_effect = _exec
        return conn

    store = PostgresHazardTrustStore("postgresql://u:p@localhost:5432/db")

    # 1. Create uses (lon, lat) order for PostGIS ST_MakePoint
    conn_create = _make_conn([None, sample_row], fetchall_seq=[[]])
    with patch.object(store, "_connect", return_value=conn_create):
        created = store.create_hazard(
            hazard_type="pothole",
            submitted_by="11111111-1111-1111-1111-111111111111",
            lat=19.8762,
            lon=75.3282,
            note="Private reporter note",
            reference_time=now_utc,
        )
    assert created["status"] == "pending"
    insert_call = next(c for c in executed if "INSERT INTO public.hazard_reports_v2" in c[0])
    assert "ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography" in insert_call[0]
    assert insert_call[1][3:5] == (75.3282, 19.8762)

    # 2. Self-confirmation blocked with 403
    conn_self = _make_conn([sample_row], fetchall_seq=[[]])
    with patch.object(store, "_connect", return_value=conn_self):
        with pytest.raises(HazardStoreError) as exc_self:
            store.confirm_or_dispute(
                hazard_id="hz-pg1",
                user_id="11111111-1111-1111-1111-111111111111",
                vote="confirm",
                reference_time=now_utc,
            )
    assert exc_self.value.status_code == 403
    assert exc_self.value.code == "SELF_CONFIRMATION_FORBIDDEN"

    # 3. Anonymized submitted_by=None allows independent confirmation & redacts private fields
    anon_row = {**sample_row, "submitted_by": None}
    confirmed_row = {**anon_row, "confirm_count": 1, "trust_score": 0.56}
    conn_indep = _make_conn(
        [anon_row, None, {"cnt": 1}, {"cnt": 0}, confirmed_row],
        fetchall_seq=[[]],
    )
    with patch.object(store, "_connect", return_value=conn_indep):
        after = store.confirm_or_dispute(
            hazard_id="hz-pg1",
            user_id="22222222-2222-2222-2222-222222222222",
            vote="confirm",
            reference_time=now_utc,
        )
    assert after["confirm_count"] == 1
    assert "note" not in after
    assert "submitted_by" not in after

    # 4. Duplicate vote blocked with 409
    conn_dup = _make_conn([sample_row, {"id": "cnf-1"}], fetchall_seq=[[]])
    with patch.object(store, "_connect", return_value=conn_dup):
        with pytest.raises(HazardStoreError) as exc_dup:
            store.confirm_or_dispute(
                hazard_id="hz-pg1",
                user_id="22222222-2222-2222-2222-222222222222",
                vote="confirm",
                reference_time=now_utc,
            )
    assert exc_dup.value.status_code == 409
    assert exc_dup.value.code == "ALREADY_CONFIRMED"

    # 5. Terminal hazard cannot be confirmed (409)
    term_row = {**sample_row, "status": "resolved"}
    conn_term = _make_conn([term_row], fetchall_seq=[[]])
    with patch.object(store, "_connect", return_value=conn_term):
        with pytest.raises(HazardStoreError) as exc_term:
            store.confirm_or_dispute(
                hazard_id="hz-pg1",
                user_id="22222222-2222-2222-2222-222222222222",
                vote="confirm",
                reference_time=now_utc,
            )
    assert exc_term.value.status_code == 409
    assert exc_term.value.code == "INVALID_STATE_TRANSITION"

    # 6. Moderator transition writes reviewer metadata & audit log
    verified_row = {
        **sample_row,
        "status": "verified",
        "reviewer_id": "33333333-3333-3333-3333-333333333333",
        "reviewer_note": "Checked on site",
        "reviewed_at": now_utc,
    }
    conn_mod = _make_conn([sample_row, verified_row], fetchall_seq=[[]])
    with patch.object(store, "_connect", return_value=conn_mod):
        res = store.transition_status(
            hazard_id="hz-pg1",
            target_status="verified",
            reviewer_id="33333333-3333-3333-3333-333333333333",
            reviewer_note="Checked on site",
            reference_time=now_utc,
        )
    assert res["status"] == "verified"
    assert res["verified"] is True
    assert res["reviewer_id"] == "33333333-3333-3333-3333-333333333333"
