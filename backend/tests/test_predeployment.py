"""Pre-deployment verification tests: compressed real OSM bundle, Postgres hazard fail-fast, prod CORS."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.config import ROOT_DIR, Settings
from app.data.loader import PRESERVED_OSM_TAGS, load_snapshot
from app.services.hazard_trust import create_hazard_store


def test_compressed_real_osm_pilot_bundle_loads_with_tags_and_facilities() -> None:
    drive_gz = ROOT_DIR / "data" / "pilot" / "osm_csn_drive.json.gz"
    walk_gz = ROOT_DIR / "data" / "pilot" / "osm_csn_walk.json.gz"
    fac_gz = ROOT_DIR / "data" / "pilot" / "osm_facilities.json.gz"

    assert drive_gz.exists() and walk_gz.exists() and fac_gz.exists()
    # Combined tracked real pilot bundle stays tiny (< 2 MB) for GitHub & Render Free
    total_mb = (drive_gz.stat().st_size + walk_gz.stat().st_size + fac_gz.stat().st_size) / 1048576
    assert total_mb < 2.0

    drive = load_snapshot(drive_gz, facilities_override_path=fac_gz)
    assert drive.snapshot_meta["is_synthetic"] is False
    assert drive.graph.number_of_nodes() == 9634
    assert drive.graph.number_of_edges() == 25185
    assert len(drive.facilities) == 20
    first_edge = next(iter(drive.edge_lookup.values()))
    assert set(PRESERVED_OSM_TAGS).issubset(set(first_edge["osm_tags"].keys()))

    walk = load_snapshot(walk_gz, facilities_override_path=fac_gz)
    assert walk.snapshot_meta["is_synthetic"] is False
    assert walk.graph.number_of_nodes() == 7028
    assert walk.graph.number_of_edges() == 19470


def test_create_hazard_store_refuses_ephemeral_sqlite_in_production(tmp_path: Path) -> None:
    # 1. Missing DATABASE_URL in production -> RuntimeError
    with pytest.raises(RuntimeError, match="DATABASE_URL is required in production"):
        create_hazard_store(tmp_path / "h.sqlite", "", environment="production")

    # 2. DATABASE_URL set, but migration 004 table missing -> RuntimeError in production
    mock_conn = MagicMock()
    mock_conn.__enter__.return_value = mock_conn
    mock_conn.execute.return_value.fetchone.return_value = (None,)
    with patch("psycopg.connect", return_value=mock_conn):
        with pytest.raises(RuntimeError, match="Migration 004"):
            create_hazard_store(
                tmp_path / "h.sqlite",
                "postgresql://u:p@localhost:5432/db",
                environment="production",
            )


def test_production_cors_has_no_localhost_fallback(monkeypatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("CORS_ORIGINS", "")
    s = Settings()
    assert s.cors_origins == []
