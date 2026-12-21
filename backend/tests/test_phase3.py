"""Phase 3 tests: incident CSV ingestion (no guessed scores, exposure bias flag) and dedicated walk graph routing."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import networkx as nx

from app.risk.carre import FactorEvidence
from app.routing.engine import compute_candidate_routes

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from ingest_incidents import ingest_incidents  # noqa: E402


def test_ingest_incidents_exposure_bias_and_no_guessing(tmp_path: Path):
    base_snap = ROOT / "data" / "fixtures" / "demo_graph_snapshot.json"
    csv_file = tmp_path / "incidents.csv"
    out_file = tmp_path / "out_snap.json"

    # One point right on Campus Gate–Begumpura edge (S-01) WITHOUT traffic_volume,
    # and one point far away (Mumbai) that must NOT match any edge.
    csv_file.write_text(
        "\n".join(
            [
                "lat,lon,severity,observed_at,source_id,license,traffic_volume",
                "19.8985,75.3130,5,2026-08-01T19:00:00Z,src-test,OGDL,",
                "19.0760,72.8777,4,2026-08-01T19:00:00Z,src-test,OGDL,10000",
            ]
        ),
        encoding="utf-8",
    )

    summary = ingest_incidents(base_snap, csv_file, out_file)
    assert summary["total_rows"] == 2
    assert summary["matched_rows"] == 1
    assert summary["unmatched_rows"] == 1
    assert summary["edges_updated"] == 1
    assert summary["edges_exposure_bias_flagged"] == 1

    doc = json.loads(out_file.read_text(encoding="utf-8"))
    assert doc["snapshot"]["is_synthetic"] is False
    flagged = [
        ev["accident_history"]
        for ev in doc["evidence"].values()
        if "accident_history" in ev and ev["accident_history"].get("source_id") == "src-official-incidents"
    ]
    assert len(flagged) == 1
    assert flagged[0]["exposure_bias"] is True


def test_dedicated_walk_graph_uses_unit_time_multiplier():
    g = nx.MultiDiGraph()
    g.add_node("A", lat=19.88, lon=75.31)
    g.add_node("B", lat=19.885, lon=75.315)
    g.add_edge(
        "A",
        "B",
        key=0,
        edge_id="W1",
        length_m=600,
        travel_min=7.5,  # Already pedestrian time at ~4.8 km/h
        mode="walk",
        access=["walk"],
        is_closed=False,
    )
    ev = {"W1": {"lighting": FactorEvidence("lighting", 0.2, 0.8)}}
    fastest, _, _ = compute_candidate_routes(g, ev, "A", "B", mode="walk")
    assert fastest is not None
    # Must NOT multiply by 6.2x again!
    assert abs(fastest.evaluation.travel_min - 7.5) < 1e-6
