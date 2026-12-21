"""Pytest shared fixtures: isolate SQLite DB to tmp_path so tests never pollute data/runtime/saferoute.sqlite."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

# Force an isolated temporary SQLite path before app.config is imported by tests.
_TMP_DIR = Path(tempfile.mkdtemp(prefix="saferoute_pytest_"))
os.environ["SQLITE_PATH"] = str(_TMP_DIR / "test_saferoute.sqlite")
os.environ["DATABASE_URL"] = ""
os.environ["ENABLE_LIVE_WEATHER"] = "false"


@pytest.fixture(autouse=True)
def _clean_env_override(monkeypatch, tmp_path: Path):
    """Ensure every test uses a clean isolated SQLite path via app.config.settings."""
    import app.config as cfg

    monkeypatch.setattr(cfg, "settings", cfg.Settings(
        sqlite_path=tmp_path / "test.sqlite",
        database_url="",
        enable_live_weather=False,
    ))
    import app.main as main_mod

    monkeypatch.setattr(main_mod, "settings", cfg.settings)
    yield
