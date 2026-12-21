"""Phase 4 tests: SpatialNodeIndex, calibrated ML validation gate, bias audit, and security headers."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.risk.carre import load_calibrated_weights
from app.routing.engine import SpatialNodeIndex, haversine_m
from app.config import settings
from app.data.loader import load_snapshot

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from train_calibrated_model import train_and_evaluate  # noqa: E402


def test_spatial_index_matches_exact_bruteforce():
    snap = load_snapshot(settings.snapshot_path)
    idx = SpatialNodeIndex(snap.graph)
    queries = [(19.898, 75.313), (19.876, 75.329), (19.862, 75.350), (19.877, 75.358)]
    for qlat, qlon in queries:
        got = idx.nearest(qlat, qlon, max_distance_m=2000.0)
        assert got is not None
        brute = min(
            snap.graph.nodes(data=True),
            key=lambda item: haversine_m(qlat, qlon, float(item[1]["lat"]), float(item[1]["lon"])),
        )
        assert got[0] == str(brute[0])


def test_calibrated_weights_refuses_synthetic_or_unvalidated(tmp_path: Path):
    csv_file = tmp_path / "train.csv"
    lines = ["lat,lon,accident_history,road_surface,lighting,weather,observed_at,label"]
    for i in range(40):
        lat = 19.85 + (i % 10) * 0.005
        lon = 75.30 + (i // 10) * 0.02
        acc = 0.8 if i % 2 == 0 else 0.2
        lbl = 1 if i % 2 == 0 else 0
        lines.append(f"{lat},{lon},{acc},0.5,0.4,0.3,2026-01-{(i % 28) + 1:02d}T10:00:00Z,{lbl}")
    csv_file.write_text("\n".join(lines), encoding="utf-8")

    out_json = tmp_path / "cal.json"
    artifact = train_and_evaluate(csv_file, out_json, is_synthetic=True)
    assert artifact["status"] == "draft_requires_validation"
    assert "spatial_holdout" in artifact["validation"]
    assert "temporal_holdout" in artifact["validation"]
    assert "quadrants" in artifact["geographic_bias_audit"]

    applied, msg = load_calibrated_weights(str(out_json))
    assert applied is False
    assert "not validated" in msg.lower()


def test_security_headers_present():
    with TestClient(app) as client:
        resp = client.get("/api/v1/health")
        assert resp.status_code == 200
        assert resp.headers.get("X-Content-Type-Options") == "nosniff"
        assert resp.headers.get("X-Frame-Options") == "DENY"
        assert resp.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
        assert "geolocation=(self)" in resp.headers.get("Permissions-Policy", "")
