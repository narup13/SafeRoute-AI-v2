"""CARRE (Confidence-Aware Risk Routing Engine) baseline implementation.

Implements Core Document 02 §3 verbatim:
  - Factors & weights (sum = 1.0):
      accident_history: 0.35
      road_surface:     0.25
      lighting:         0.20
      weather:          0.20
  - Provisional prior when missing (q_i = 0): p_i = 0.5
  - Edge risk:       r_e = sum_i w_i * [q_i * x_i + (1 - q_i) * p_i]
  - Edge confidence: c_e = sum_i w_i * q_i
  - Route time:      T   = sum_e t_e
  - Exposure:        E   = sum_e (t_e * r_e)
  - Confidence:      C   = 100 * sum_e (t_e * c_e) / T
  - Score:           S   = 100 * (1 - E / T)
  - Optimization:    cost_e = t_e * [1 + lambda * r_e + mu * (1 - c_e)]
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Mapping

FACTOR_WEIGHTS: dict[str, float] = {
    "accident_history": 0.35,
    "road_surface": 0.25,
    "lighting": 0.20,
    "weather": 0.20,
}

# Provisional mode-specific weight profiles (all sum to 1.00).
# Two-wheeler & walk profiles must be calibrated on mode-specific graphs before a public pilot.
MODE_FACTOR_WEIGHTS: dict[str, dict[str, float]] = {
    "drive": FACTOR_WEIGHTS,
    "two_wheeler": {
        "accident_history": 0.25,
        "road_surface": 0.32,  # Potholes & loose gravel affect two-wheelers more strongly
        "lighting": 0.20,
        "weather": 0.23,       # Wet roads & visibility carry higher exposure
    },
    "walk": {
        "accident_history": 0.28,
        "road_surface": 0.22,
        "lighting": 0.32,      # Night lighting carries highest sensitivity for pedestrians
        "weather": 0.18,
    },
}

# Speed multipliers relative to baseline drive edge travel_min (scaffolding when single graph is used).
MODE_TIME_MULTIPLIERS: dict[str, float] = {
    "drive": 1.0,
    "two_wheeler": 0.94,
    "walk": 6.2,  # ~4.8 km/h walking vs ~30 km/h urban drive average
}


def get_factor_weights(mode: str = "drive") -> dict[str, float]:
    return MODE_FACTOR_WEIGHTS.get(mode, FACTOR_WEIGHTS)


def load_calibrated_weights(artifact_path: str) -> tuple[bool, str]:
    """Optionally load a validated calibrated ML weight artifact into the drive baseline.

    Refuses to promote any artifact whose status != 'validated' or whose weights fail sum=1.
    Returns: (applied, status_message)
    """
    if not artifact_path:
        return (False, "Using transparent baseline CARRE weights.")
    import json
    from pathlib import Path

    path = Path(artifact_path)
    if not path.exists():
        return (False, f"Calibrated weights file not found at {path}; keeping baseline.")
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc.get("status") != "validated" or doc.get("is_synthetic_training", True):
        return (False, "Calibrated artifact is not validated on real data; keeping baseline.")
    weights = doc.get("calibrated_weights")
    if not isinstance(weights, dict) or set(weights.keys()) != set(FACTOR_WEIGHTS.keys()):
        return (False, "Invalid calibrated weight keys; keeping baseline.")
    total = sum(float(v) for v in weights.values())
    if abs(total - 1.0) > 0.01:
        return (False, f"Calibrated weights sum to {total:.4f} (expected 1.0); keeping baseline.")
    MODE_FACTOR_WEIGHTS["drive"] = {k: float(weights[k]) for k in FACTOR_WEIGHTS}
    return (True, f"Loaded validated calibrated weights ({doc.get('model_version', 'ml')}).")

FACTOR_LABELS: dict[str, str] = {
    "accident_history": "Accident history",
    "road_surface": "Road surface",
    "lighting": "Lighting",
    "weather": "Weather",
}

DEFAULT_PRIOR: float = 0.5
DEFAULT_LAMBDA: float = 2.0
DEFAULT_MU: float = 0.5
CANDIDATE_LAMBDAS: tuple[float, ...] = (0.0, 0.5, 1.0, 2.0, 4.0, 8.0, 15.0)
CONFIDENCE_THRESHOLD: float = 60.0
CONFIDENCE_GAP_TOLERANCE: float = 15.0
COVERAGE_GAP_TOLERANCE: float = 0.25


@dataclass(frozen=True)
class FactorEvidence:
    factor: str
    value: float | None  # normalized hazard x_i in [0, 1], or None when missing
    quality: float  # q_i in [0, 1]; forced to 0 when missing or expired
    is_expired: bool = False
    is_synthetic: bool = True
    observed_at: str | None = None
    expires_at: str | None = None
    source_id: str | None = None


@dataclass(frozen=True)
class EdgeMetrics:
    edge_id: str
    travel_min: float
    risk: float  # r_e in [0, 1]
    confidence: float  # c_e in [0, 1]
    factor_risk: dict[str, float]
    factor_quality: dict[str, float]
    factor_hazard: dict[str, float | None]
    observed_factors: tuple[str, ...]
    missing_factors: tuple[str, ...]


def clamp01(value: float) -> float:
    if value < 0.0:
        return 0.0
    if value > 1.0:
        return 1.0
    return float(value)


def parse_iso_utc(ts: str | None) -> datetime | None:
    if not ts:
        return None
    text = ts.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def is_nighttime(departure_time: datetime | None) -> bool:
    """Return True for evening/night hours (18:00–05:59 local IST +05:30)."""
    if departure_time is None:
        return False
    dt = departure_time
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    # Approximate IST offset (+05:30) without requiring external tzdata packages on Windows.
    ist_hour = (dt.astimezone(timezone.utc).hour + 5 + ((dt.minute + 30) // 60)) % 24
    return ist_hour >= 18 or ist_hour < 6


def is_evidence_expired(ev: FactorEvidence, reference_time: datetime | None = None) -> bool:
    if ev.is_expired:
        return True
    exp = parse_iso_utc(ev.expires_at)
    if exp is None:
        return False
    ref = reference_time or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    return exp < ref.astimezone(timezone.utc)


def compute_edge_metrics(
    edge_id: str,
    travel_min: float,
    evidence_map: Mapping[str, FactorEvidence],
    *,
    prior: float = DEFAULT_PRIOR,
    reference_time: datetime | None = None,
    nighttime: bool = False,
    mode: str = "drive",
) -> EdgeMetrics:
    """Calculate r_e and c_e for a single directed road edge."""
    if travel_min < 0:
        raise ValueError(f"travel_min must be non-negative for edge {edge_id}")

    weights = get_factor_weights(mode)
    risk = 0.0
    confidence = 0.0
    factor_risk: dict[str, float] = {}
    factor_quality: dict[str, float] = {}
    factor_hazard: dict[str, float | None] = {}
    observed: list[str] = []
    missing: list[str] = []

    for factor, weight in weights.items():
        ev = evidence_map.get(factor)
        expired = is_evidence_expired(ev, reference_time) if ev is not None else False
        if ev is None or ev.value is None or expired or ev.quality <= 0.0:
            q_i = 0.0
            x_i = None
            r_i = clamp01(prior)
            missing.append(factor)
        else:
            q_i = clamp01(ev.quality)
            x_i = clamp01(ev.value)
            # Lighting matters more at night; daytime lighting observations carry lower hazard weight
            # while remaining strictly monotonic with the reported hazard value.
            if factor == "lighting" and not nighttime:
                x_effective = clamp01(x_i * 0.45)
            else:
                x_effective = x_i
            r_i = clamp01(q_i * x_effective + (1.0 - q_i) * clamp01(prior))
            observed.append(factor)

        risk += weight * r_i
        confidence += weight * q_i
        factor_risk[factor] = r_i
        factor_quality[factor] = q_i
        factor_hazard[factor] = x_i

    return EdgeMetrics(
        edge_id=edge_id,
        travel_min=float(travel_min),
        risk=clamp01(risk),
        confidence=clamp01(confidence),
        factor_risk=factor_risk,
        factor_quality=factor_quality,
        factor_hazard=factor_hazard,
        observed_factors=tuple(observed),
        missing_factors=tuple(missing),
    )


def optimization_edge_cost(
    travel_min: float,
    risk: float,
    confidence: float,
    lam: float = DEFAULT_LAMBDA,
    mu: float = DEFAULT_MU,
) -> float:
    """Nonnegative Dijkstra edge weight: t_e * [1 + lambda * r_e + mu * (1 - c_e)]."""
    t_e = max(0.0, float(travel_min))
    r_e = clamp01(risk)
    c_e = clamp01(confidence)
    if lam < 0.0 or mu < 0.0:
        raise ValueError("lambda and mu must be non-negative to preserve Dijkstra optimality.")
    return t_e * (1.0 + lam * r_e + mu * (1.0 - c_e))


@dataclass(frozen=True)
class RouteEvaluation:
    travel_min: float
    exposure_risk_min: float
    confidence: float  # 0–100
    score: float  # 0–100
    factor_exposure: dict[str, float]
    factor_quality_avg: dict[str, float]
    factor_hazard_avg: dict[str, float | None]
    factor_missing_fraction: dict[str, float]
    overall_missing_factors: tuple[str, ...]


def evaluate_route(edges: list[EdgeMetrics], mode: str = "drive") -> RouteEvaluation:
    """Aggregate edge metrics into route-level T, E, C, S and factor breakdowns."""
    weights = get_factor_weights(mode)
    total_time = sum(e.travel_min for e in edges)
    if total_time <= 0.0:
        return RouteEvaluation(
            travel_min=0.0,
            exposure_risk_min=0.0,
            confidence=0.0,
            score=0.0,
            factor_exposure={f: 0.0 for f in weights},
            factor_quality_avg={f: 0.0 for f in weights},
            factor_hazard_avg={f: None for f in weights},
            factor_missing_fraction={f: 1.0 for f in weights},
            overall_missing_factors=tuple(weights.keys()),
        )

    exposure = sum(e.travel_min * e.risk for e in edges)
    conf_num = sum(e.travel_min * e.confidence for e in edges)
    confidence = max(0.0, min(100.0, 100.0 * conf_num / total_time))
    score = max(0.0, min(100.0, 100.0 * (1.0 - exposure / total_time)))

    factor_exposure: dict[str, float] = {}
    factor_quality_avg: dict[str, float] = {}
    factor_hazard_avg: dict[str, float | None] = {}
    factor_missing_fraction: dict[str, float] = {}
    missing_factors: list[str] = []

    for factor, weight in weights.items():
        f_exp = sum(e.travel_min * weight * e.factor_risk[factor] for e in edges)
        f_qual = sum(e.travel_min * e.factor_quality[factor] for e in edges) / total_time
        obs_time = sum(
            e.travel_min for e in edges if e.factor_hazard[factor] is not None and e.factor_quality[factor] > 0
        )
        miss_frac = max(0.0, min(1.0, 1.0 - (obs_time / total_time)))
        if obs_time > 0:
            obs_hazard = sum(
                e.travel_min * e.factor_hazard[factor]  # type: ignore[operator]
                for e in edges
                if e.factor_hazard[factor] is not None and e.factor_quality[factor] > 0
            ) / obs_time
        else:
            obs_hazard = None

        factor_exposure[factor] = f_exp
        factor_quality_avg[factor] = f_qual
        factor_hazard_avg[factor] = obs_hazard
        factor_missing_fraction[factor] = miss_frac
        if miss_frac > 0.20:
            missing_factors.append(factor)

    return RouteEvaluation(
        travel_min=total_time,
        exposure_risk_min=exposure,
        confidence=confidence,
        score=score,
        factor_exposure=factor_exposure,
        factor_quality_avg=factor_quality_avg,
        factor_hazard_avg=factor_hazard_avg,
        factor_missing_fraction=factor_missing_fraction,
        overall_missing_factors=tuple(missing_factors),
    )


def evaluate_comparability(
    fastest: RouteEvaluation,
    candidate: RouteEvaluation,
    *,
    min_confidence: float = CONFIDENCE_THRESHOLD,
    confidence_gap_tolerance: float = CONFIDENCE_GAP_TOLERANCE,
    coverage_gap_tolerance: float = COVERAGE_GAP_TOLERANCE,
) -> tuple[bool, bool, str | None, float]:
    """Check whether lower-risk recommendation badge is allowed.

    Returns: (eligible_to_recommend, coverage_comparable, suppression_reason, confidence_gap)
    """
    conf_gap = abs(fastest.confidence - candidate.confidence)

    if fastest.confidence < min_confidence or candidate.confidence < min_confidence:
        low_val = min(fastest.confidence, candidate.confidence)
        return (
            False,
            False,
            f"Evidence confidence ({low_val:.0f}/100) is below the {min_confidence:.0f}/100 minimum threshold.",
            conf_gap,
        )

    if conf_gap > confidence_gap_tolerance:
        return (
            False,
            False,
            f"Route evidence confidence differs by {conf_gap:.0f} points (tolerance {confidence_gap_tolerance:.0f}).",
            conf_gap,
        )

    for factor in FACTOR_WEIGHTS:
        gap = abs(fastest.factor_missing_fraction[factor] - candidate.factor_missing_fraction[factor])
        if gap > coverage_gap_tolerance:
            label = FACTOR_LABELS[factor]
            return (
                False,
                False,
                f"{label} evidence coverage is not comparable between routes ({gap * 100:.0f}% gap).",
                conf_gap,
            )

    return (True, True, None, conf_gap)
