"""SafeRoute AI v2.0 Phase 1 Foundation Tests.

Covers all 5 approved Phase 1 tasks:
  1. load_dotenv() initialization & OS env var precedence (override=False)
  2. Supabase vs generic Postgres dialect detection (no silent mock fallback on failure)
  3. Preservation of all 12 OSM attributes in loader.py (missing stays None)
  4. Break-glass key DISABLED by default (rejected even when MODERATOR_API_KEY is set)
  5. Cloudflare Turnstile replay protection, expired/invalid rejection, and prod test-key block
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient

import app.config as cfg
from app.data.db import PostgresPostGISDatabase, create_database
from app.data.loader import PRESERVED_OSM_TAGS, load_snapshot
from app.main import app
from app.services import turnstile as ts_mod


def test_dotenv_preserves_os_env_precedence(monkeypatch, tmp_path: Path):
    env_file = tmp_path / ".env"
    env_file.write_text("SR_TEST_PRECEDENCE=from_dotenv\nSR_TEST_ONLY_FILE=file_val\n", encoding="utf-8")
    monkeypatch.setenv("SR_TEST_PRECEDENCE", "from_os")
    monkeypatch.delenv("SR_TEST_ONLY_FILE", raising=False)
    load_dotenv(dotenv_path=env_file, override=False)
    assert os.environ["SR_TEST_PRECEDENCE"] == "from_os"
    assert os.environ["SR_TEST_ONLY_FILE"] == "file_val"
    assert cfg.DEFAULT_ENV_PATH == cfg.ROOT_DIR / ".env"


def test_create_database_does_not_silently_fallback_on_failure(monkeypatch, tmp_path: Path):
    def boom(self, *_args, **_kwargs):
        raise RuntimeError("Supabase unreachable")

    monkeypatch.setattr(PostgresPostGISDatabase, "_inspect_and_init_schema", boom)
    with pytest.raises(RuntimeError, match="Supabase unreachable"):
        create_database(tmp_path / "local.sqlite", "postgresql://bad-host/db")


def test_loader_preserves_all_12_osm_tags_with_missing_as_none(tmp_path: Path):
    snap = {
        "snapshot": {
            "id": "osm-tag-test",
            "graph_version": "v1",
            "evidence_version": "v1",
            "created_at": "2026-12-22T00:00:00Z",
            "model_version": "carre-v1.0.0-baseline",
            "is_synthetic": False,
        },
        "nodes": [
            {"id": "n1", "lat": 19.88, "lon": 75.31},
            {"id": "n2", "lat": 19.881, "lon": 75.312},
        ],
        "edges": [
            {
                "edge_id": "E1",
                "u": "n1",
                "v": "n2",
                "key": 0,
                "name": "Jalna Rd",
                "length_m": 250.0,
                "travel_min": 0.6,
                "mode": "drive",
                "access": ["drive"],
                "is_closed": False,
                "osm_tags": {
                    "highway": "primary",
                    "surface": "asphalt",
                    "lit": "yes",
                    "lanes": "4",
                    "bridge": "yes",
                    # Other tags intentionally omitted to verify they remain None (not fabricated)
                },
            }
        ],
        "evidence": {},
        "sources": [],
    }
    p = tmp_path / "osm_tags.json"
    p.write_text(json.dumps(snap), encoding="utf-8")
    loaded = load_snapshot(p)
    tags = loaded.edge_lookup["E1"]["osm_tags"]
    assert set(PRESERVED_OSM_TAGS) == set(tags.keys())
    assert tags["highway"] == "primary"
    assert tags["surface"] == "asphalt"
    assert tags["lit"] == "yes"
    assert tags["lanes"] == "4"
    assert tags["bridge"] == "yes"
    # Missing tags MUST remain None (never fabricated)
    assert tags["smoothness"] is None
    assert tags["sidewalk"] is None
    assert tags["incline"] is None
    assert tags["tunnel"] is None
    assert tags["maxspeed"] is None
    assert tags["oneway"] is None


def test_break_glass_key_disabled_by_default_and_rejected(monkeypatch, tmp_path: Path):
    s = cfg.Settings(
        sqlite_path=tmp_path / "bg.sqlite",
        database_url="",
        enable_live_weather=False,
        enable_break_glass_key=False,  # default OFF
        moderator_api_key="my-emergency-secret-key",
        supabase_url="",
        supabase_jwt_secret="",
    )
    monkeypatch.setattr(cfg, "settings", s)
    monkeypatch.setattr("app.main.settings", s)

    with TestClient(app) as client:
        r = client.get(
            "/api/v1/admin/reports",
            headers={"Authorization": "Bearer my-emergency-secret-key"},
        )
        assert r.status_code == 503
        assert "disabled" in r.json()["error"]["message"].lower()


def test_turnstile_replay_expired_and_prod_test_key_guard(monkeypatch):
    ts_mod.clear_replay_cache()

    # 1. Production must reject official Cloudflare test secret key
    with pytest.raises(Exception) as exc_prod:
        ts_mod.verify_turnstile_token(
            "some-tok",
            "127.0.0.1",
            secret_key="1x0000000000000000000000000000000AA",
            environment="production",
        )
    assert getattr(exc_prod.value, "status_code", None) == 503

    # 2. Mock successful Siteverify response -> first use succeeds, second identical token REPLAYED (403)
    calls = {"n": 0}

    class _FakeResp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"success": True, "error-codes": []}

    class _FakeClient:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def post(self, *_a, **_kw):
            calls["n"] += 1
            return _FakeResp()

    monkeypatch.setattr(ts_mod.httpx, "Client", _FakeClient)

    ts_mod.verify_turnstile_token(
        "single-use-token-abc",
        "127.0.0.1",
        secret_key="real-looking-secret-key-for-dev",
        environment="development",
    )
    assert calls["n"] == 1

    with pytest.raises(Exception) as exc_replay:
        ts_mod.verify_turnstile_token(
            "single-use-token-abc",
            "127.0.0.1",
            secret_key="real-looking-secret-key-for-dev",
            environment="development",
        )
    assert getattr(exc_replay.value, "status_code", None) == 403
    assert exc_replay.value.detail["code"] == "BOT_CHECK_REPLAYED"
    assert calls["n"] == 1  # Blocked locally before hitting Cloudflare a second time!

    # 3. Expired / timeout-or-duplicate response from Cloudflare
    class _ExpiredResp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"success": False, "error-codes": ["timeout-or-duplicate"]}

    class _ExpiredClient(_FakeClient):
        def post(self, *_a, **_kw):
            return _ExpiredResp()

    monkeypatch.setattr(ts_mod.httpx, "Client", _ExpiredClient)
    with pytest.raises(Exception) as exc_exp:
        ts_mod.verify_turnstile_token(
            "expired-token-xyz",
            "127.0.0.1",
            secret_key="real-looking-secret-key-for-dev",
            environment="development",
        )
    assert getattr(exc_exp.value, "status_code", None) == 403
    assert exc_exp.value.detail["code"] == "BOT_CHECK_EXPIRED_OR_USED"
