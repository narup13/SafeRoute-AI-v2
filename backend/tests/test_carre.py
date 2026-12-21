"""Unit tests for CARRE risk scoring engine (Core Document 02 §3 & §10)."""

from __future__ import annotations

import math

import pytest

from app.risk.carre import (
    FACTOR_WEIGHTS,
    FactorEvidence,
    compute_edge_metrics,
    evaluate_comparability,
    evaluate_route,
    optimization_edge_cost,
)


def test_factor_weights_sum_to_one():
    assert math.isclose(sum(FACTOR_WEIGHTS.values()), 1.0, rel_tol=1e-9)


def test_worked_example_bounds_and_formulas():
    # Verify exact worked-example relationships: score = 100*(1 - E/T), confidence = 100*sum(t*c)/T
    e1 = compute_edge_metrics(
        "E1",
        travel_min=20.0,
        evidence_map={
            "accident_history": FactorEvidence("accident_history", 0.5, 0.8),
            "road_surface": FactorEvidence("road_surface", 0.5, 0.8),
            "lighting": FactorEvidence("lighting", 0.5, 0.8),
            "weather": FactorEvidence("weather", 0.5, 0.8),
        },
        nighttime=True,
    )
    ev = evaluate_route([e1])
    assert math.isclose(ev.travel_min, 20.0, rel_tol=1e-6)
    assert math.isclose(ev.exposure_risk_min, 10.0, rel_tol=1e-6)
    assert math.isclose(ev.score, 50.0, rel_tol=1e-6)
    assert math.isclose(ev.confidence, 80.0, rel_tol=1e-6)


def test_missing_data_uses_prior_and_zero_confidence():
    e = compute_edge_metrics("E-miss", travel_min=10.0, evidence_map={})
    assert math.isclose(e.risk, 0.5, rel_tol=1e-6)
    assert math.isclose(e.confidence, 0.0, rel_tol=1e-6)
    assert set(e.missing_factors) == set(FACTOR_WEIGHTS.keys())


def test_expired_evidence_not_treated_as_current():
    e = compute_edge_metrics(
        "E-exp",
        travel_min=5.0,
        evidence_map={
            "accident_history": FactorEvidence(
                "accident_history", 0.1, 0.9, expires_at="2020-01-01T00:00:00Z"
            )
        },
    )
    assert "accident_history" in e.missing_factors
    assert math.isclose(e.confidence, 0.0, rel_tol=1e-6)
    assert math.isclose(e.risk, 0.5, rel_tol=1e-6)


def test_monotonic_hazard_response():
    low = compute_edge_metrics(
        "L",
        travel_min=5.0,
        evidence_map={"accident_history": FactorEvidence("accident_history", 0.1, 0.9)},
        nighttime=True,
    )
    high = compute_edge_metrics(
        "H",
        travel_min=5.0,
        evidence_map={"accident_history": FactorEvidence("accident_history", 0.9, 0.9)},
        nighttime=True,
    )
    assert high.risk > low.risk
    assert optimization_edge_cost(5.0, high.risk, high.confidence) > optimization_edge_cost(
        5.0, low.risk, low.confidence
    )


def test_score_and_confidence_bounds():
    best = compute_edge_metrics(
        "B",
        travel_min=8.0,
        evidence_map={f: FactorEvidence(f, 0.0, 1.0) for f in FACTOR_WEIGHTS},
        nighttime=True,
    )
    worst = compute_edge_metrics(
        "W",
        travel_min=8.0,
        evidence_map={f: FactorEvidence(f, 1.0, 1.0) for f in FACTOR_WEIGHTS},
        nighttime=True,
    )
    assert 0.0 <= best.risk <= 1.0 and 0.0 <= best.confidence <= 1.0
    assert 0.0 <= worst.risk <= 1.0 and 0.0 <= worst.confidence <= 1.0
    ev_best = evaluate_route([best])
    ev_worst = evaluate_route([worst])
    assert math.isclose(ev_best.score, 100.0, rel_tol=1e-6)
    assert math.isclose(ev_worst.score, 0.0, rel_tol=1e-6)


def test_low_confidence_and_gap_suppression():
    def make_route(q: float, risk_val: float):
        edge = compute_edge_metrics(
            "X",
            travel_min=10.0,
            evidence_map={f: FactorEvidence(f, risk_val, q) for f in FACTOR_WEIGHTS},
            nighttime=True,
        )
        return evaluate_route([edge])

    ok, comp, reason, _ = evaluate_comparability(make_route(0.45, 0.6), make_route(0.85, 0.2))
    assert not ok
    assert not comp
    assert reason is not None and "below" in reason.lower()

    ok_gap, comp_gap, reason_gap, gap = evaluate_comparability(make_route(0.65, 0.6), make_route(0.90, 0.2))
    assert not ok_gap
    assert not comp_gap
    assert gap > 15.0
    assert reason_gap is not None and "differs" in reason_gap.lower()

    ok_good, comp_good, reason_good, _ = evaluate_comparability(make_route(0.80, 0.7), make_route(0.85, 0.3))
    assert ok_good
    assert comp_good
    assert reason_good is None


def test_negative_lambda_rejected():
    with pytest.raises(ValueError):
        optimization_edge_cost(5.0, 0.5, 0.5, lam=-1.0)
