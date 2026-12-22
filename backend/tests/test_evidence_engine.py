"""Unit & integration tests for the Evidence-Aware Risk & Confidence Engine (v2.0 Phase 1)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.risk.evidence_engine import (
    EvidenceEngineConfig,
    EvidenceObservation,
    compute_freshness,
    evaluate_edge_evidence,
    evaluate_route_evidence,
)

REF_NOW = datetime(2026, 12, 22, 18, 0, 0, tzinfo=timezone.utc)


def _ts(hours_ago: float) -> str:
    return (REF_NOW - timedelta(hours=hours_ago)).isoformat()


def test_missing_data_distinct_from_observed_low_risk() -> None:
    """Missing observations MUST NOT be scored as zero risk."""
    missing = evaluate_edge_evidence("E-MISSING", [], reference_time=REF_NOW)
    low_risk = evaluate_edge_evidence(
        "E-LOW",
        [
            EvidenceObservation(
                factor="accident_history",
                value=0.0,
                source_id="src-official",
                evidence_type="official_verified",
                observed_at=_ts(24),
            ),
            EvidenceObservation(
                factor="road_surface",
                value=0.0,
                source_id="src-audit",
                evidence_type="moderator_verified_audit",
                observed_at=_ts(12),
            ),
            EvidenceObservation(
                factor="lighting",
                value=0.0,
                source_id="src-osm",
                evidence_type="osm_tag",
                observed_at=_ts(24),
            ),
            EvidenceObservation(
                factor="weather",
                value=0.0,
                source_id="src-open-meteo",
                evidence_type="regional_weather",
                observed_at=_ts(0.2),
            ),
        ],
        reference_time=REF_NOW,
        nighttime=True,
    )

    assert missing.evidence_status == "insufficient_evidence"
    assert missing.evidence_confidence_score == 0.0
    assert missing.components.coverage == 0.0
    assert missing.base_safety_score == 50.0  # neutral prior 0.5 -> 50, NOT 100
    assert missing.uncertainty_adjusted_score == 40.0  # pulled to conservative prior
    assert set(missing.missing_factors) == {"accident_history", "road_surface", "lighting", "weather"}

    assert low_risk.evidence_status == "sufficient"
    assert low_risk.components.coverage == 1.0
    assert low_risk.base_safety_score == 100.0
    assert low_risk.evidence_confidence_score > 75.0
    assert low_risk.uncertainty_adjusted_score > missing.uncertainty_adjusted_score
    assert low_risk.missing_factors == ()
    assert low_risk.has_synthetic_data is False


def test_stale_and_expired_observations_decay_and_fallback() -> None:
    """Freshness decays monotonically with age; expired records revert to prior."""
    obs_fresh = EvidenceObservation(
        factor="weather", value=0.1, source_id="src-open-meteo", evidence_type="regional_weather", observed_at=_ts(0.2)
    )
    obs_mid = EvidenceObservation(
        factor="weather", value=0.1, source_id="src-open-meteo", evidence_type="regional_weather", observed_at=_ts(2.0)
    )
    obs_expired = EvidenceObservation(
        factor="weather",
        value=0.0,
        source_id="src-open-meteo",
        evidence_type="regional_weather",
        observed_at=_ts(12.0),
        expires_at=_ts(1.0),
    )

    f_fresh, exp1 = compute_freshness(obs_fresh, half_life_hours=2.0, reference_time=REF_NOW)
    f_mid, exp2 = compute_freshness(obs_mid, half_life_hours=2.0, reference_time=REF_NOW)
    f_old, exp3 = compute_freshness(obs_expired, half_life_hours=2.0, reference_time=REF_NOW)

    assert not exp1 and not exp2 and exp3
    assert f_fresh > f_mid > f_old == 0.0
    assert abs(f_mid - 0.5) < 0.01

    edge = evaluate_edge_evidence("E-STALE", [obs_expired], reference_time=REF_NOW)
    assert "weather" in edge.stale_factors
    w_factor = next(f for f in edge.factors if f.factor == "weather")
    assert w_factor.status == "stale"
    assert w_factor.effective_hazard == 0.5  # prior, NOT 0.0!
    assert w_factor.observed_count == 0
    assert w_factor.stale_count == 1
    assert edge.evidence_status == "insufficient_evidence"


def test_conflicting_reports_reduce_agreement_and_flag_range() -> None:
    """Conflicting observations (0.1 vs 0.9) reduce agreement and prevent 'sufficient' status."""
    obs = [
        EvidenceObservation(
            factor="road_surface",
            value=0.1,
            source_id="src-a",
            evidence_type="moderator_verified_audit",
            observed_at=_ts(1),
        ),
        EvidenceObservation(
            factor="road_surface",
            value=0.9,
            source_id="src-b",
            evidence_type="moderator_verified_audit",
            observed_at=_ts(1),
        ),
        EvidenceObservation(
            factor="accident_history",
            value=0.2,
            source_id="src-official",
            evidence_type="official_verified",
            observed_at=_ts(10),
        ),
        EvidenceObservation(
            factor="lighting",
            value=0.2,
            source_id="src-osm",
            evidence_type="osm_tag",
            observed_at=_ts(10),
        ),
        EvidenceObservation(
            factor="weather",
            value=0.2,
            source_id="src-open-meteo",
            evidence_type="regional_weather",
            observed_at=_ts(0.1),
        ),
    ]
    edge = evaluate_edge_evidence("E-CONFLICT", obs, reference_time=REF_NOW)
    assert "road_surface" in edge.conflict_factors
    rs = next(f for f in edge.factors if f.factor == "road_surface")
    assert rs.status == "conflicting"
    assert rs.has_conflict is True
    assert rs.value_min == 0.1
    assert rs.value_max == 0.9
    assert rs.agreement < 0.30
    assert edge.evidence_status != "sufficient"


def test_invalid_inputs_rejected() -> None:
    """Out-of-range values, bad reliability, and empty identifiers must raise ValueError."""
    with pytest.raises(ValueError):
        EvidenceObservation(factor="weather", value=1.5, source_id="s")
    with pytest.raises(ValueError):
        EvidenceObservation(factor="weather", value=-0.1, source_id="s")
    with pytest.raises(ValueError):
        EvidenceObservation(factor="weather", value=0.5, source_id="s", reliability=2.0)
    with pytest.raises(ValueError):
        EvidenceObservation(factor="", value=0.5, source_id="s")
    with pytest.raises(ValueError):
        EvidenceObservation(factor="weather", value=0.5, source_id="  ")
    with pytest.raises(ValueError):
        EvidenceObservation(factor="weather", value=float("nan"), source_id="s")


def test_config_weight_validation() -> None:
    """Heuristic config must reject weights that don't sum to 1.0 or invalid priors."""
    with pytest.raises(ValueError):
        EvidenceEngineConfig(w_coverage=0.5, w_freshness=0.5, w_reliability=0.5, w_agreement=0.5)
    with pytest.raises(ValueError):
        EvidenceEngineConfig(
            factor_weights={"accident_history": 0.5, "road_surface": 0.5, "lighting": 0.5, "weather": 0.0}
        )
    with pytest.raises(ValueError):
        EvidenceEngineConfig(missing_hazard_prior=1.2)
    with pytest.raises(ValueError):
        EvidenceEngineConfig(conservative_prior_score=-5.0)


def test_synthetic_data_separation_and_score_boundaries() -> None:
    """Synthetic provenance flag must stay separated from real observations; scores bounded."""
    edge = evaluate_edge_evidence(
        "E-SYN",
        [
            EvidenceObservation(
                factor="accident_history",
                value=1.0,
                source_id="src-demo-fixture",
                evidence_type="synthetic_fixture",
                observed_at=_ts(1),
                is_synthetic=True,
            ),
            EvidenceObservation(
                factor="weather",
                value=0.0,
                source_id="src-open-meteo",
                evidence_type="regional_weather",
                observed_at=_ts(0.1),
                is_synthetic=False,
            ),
        ],
        reference_time=REF_NOW,
    )
    assert edge.has_synthetic_data is True
    assert 0.0 <= edge.base_safety_score <= 100.0
    assert 0.0 <= edge.evidence_confidence_score <= 100.0
    assert 0.0 <= edge.uncertainty_adjusted_score <= 100.0
    assert 0.0 <= edge.components.coverage <= 1.0
    assert 0.0 <= edge.components.freshness <= 1.0
    assert 0.0 <= edge.components.source_reliability <= 1.0
    assert 0.0 <= edge.components.agreement <= 1.0


def test_route_summary_empty_and_unknown_distance_share() -> None:
    empty = evaluate_route_evidence([])
    assert empty.evidence_status == "insufficient_evidence"
    assert empty.unknown_distance_share == 1.0
    assert empty.evidence_confidence_score == 0.0

    sparse = evaluate_edge_evidence("E-1", [], reference_time=REF_NOW)
    full = evaluate_edge_evidence(
        "E-2",
        [
            EvidenceObservation(factor="accident_history", value=0.2, source_id="s1", observed_at=_ts(5)),
            EvidenceObservation(factor="road_surface", value=0.2, source_id="s2", observed_at=_ts(5)),
            EvidenceObservation(factor="lighting", value=0.2, source_id="s3", observed_at=_ts(5)),
            EvidenceObservation(factor="weather", value=0.2, source_id="s4", observed_at=_ts(0.1)),
        ],
        reference_time=REF_NOW,
    )
    summary = evaluate_route_evidence([(sparse, 2.0, 400.0), (full, 2.0, 600.0)])
    assert abs(summary.unknown_distance_share - 0.4) < 1e-3
    assert summary.source_ids == ("s1", "s2", "s3", "s4")
    assert any(item["code"] == "MISSING_FACTORS" for item in summary.structured_explanations)


def test_v2_evidence_endpoint_and_validation() -> None:
    with TestClient(app) as client:
        resp = client.post(
            "/api/v2/evidence/evaluate",
            json={
                "edge_id": "E-API-1",
                "observations": [
                    {
                        "factor": "accident_history",
                        "value": 0.25,
                        "source_id": "src-official",
                        "evidence_type": "official_verified",
                        "observed_at": _ts(48),
                    },
                    {
                        "factor": "road_surface",
                        "value": 0.30,
                        "source_id": "src-audit",
                        "evidence_type": "moderator_verified_audit",
                        "observed_at": _ts(24),
                    },
                ],
                "reference_time": REF_NOW.isoformat(),
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["edge_id"] == "E-API-1"
        assert "base_safety_score" in body
        assert "evidence_confidence_score" in body
        assert "uncertainty_adjusted_score" in body
        assert set(body["components"].keys()) == {
            "coverage",
            "freshness",
            "source_reliability",
            "agreement",
        }
        assert "not a validated probability" in body["disclaimer"].lower()

        bad = client.post(
            "/api/v2/evidence/evaluate",
            json={
                "edge_id": "E-BAD",
                "observations": [
                    {
                        "factor": "weather",
                        "value": 1.8,
                        "source_id": "src-bad",
                    }
                ],
            },
        )
        assert bad.status_code == 422

        extra = client.post(
            "/api/v2/evidence/evaluate",
            json={
                "edge_id": "E-EXTRA",
                "observations": [],
                "unexpected_field": True,
            },
        )
        assert extra.status_code == 422


def test_v1_compare_backward_compatible_with_evidence_summary() -> None:
    """Existing /api/v1/routes/compare contract preserved with additive evidence_summary."""
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/routes/compare",
            json={
                "origin": {"lat": 19.9016, "lon": 75.3118},
                "destination": {"lat": 19.8762, "lon": 75.3282},
                "mode": "drive",
                "detour_cap": 0.25,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        # Original v1.0 contract fields remain intact
        assert "disclaimer" in data
        assert "routes" in data and len(data["routes"]) >= 1
        assert "comparison" in data
        assert "reasons" in data

        # Additive v2.0 evidence_summary present at top level & per route
        ev = data["evidence_summary"]
        assert ev is not None
        assert ev["evidence_status"] in ("sufficient", "limited", "insufficient_evidence")
        assert 0.0 <= ev["base_safety_score"] <= 100.0
        assert 0.0 <= ev["evidence_confidence_score"] <= 100.0
        assert 0.0 <= ev["uncertainty_adjusted_score"] <= 100.0
        assert 0.0 <= ev["unknown_distance_share"] <= 1.0
        assert set(ev["components"].keys()) == {
            "coverage",
            "freshness",
            "source_reliability",
            "agreement",
        }
        assert data["routes"][0]["evidence_summary"] is not None
