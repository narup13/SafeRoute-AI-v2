"""Modular Evidence-Aware Risk & Confidence Engine (SafeRoute AI v2.0 Phase 1).

Design rules:
  - Purely deterministic and rule-based — NO LLM calls generate numerical scores.
  - Heuristic proxies only — NEVER described as validated probabilities or ML predictions.
  - Strictly distinguishes MISSING (unobserved) from OBSERVED LOW-RISK conditions.
  - Preserves source provenance, observation timestamps, evidence types, and synthetic flags.
  - Returns three separate scores:
      1. base_safety_score         [0, 100]  (from hazards + explicit neutral prior on missing)
      2. evidence_confidence_score [0, 100]  (coverage, freshness, reliability, agreement)
      3. uncertainty_adjusted_score[0, 100]  (conservative blend pulling low-evidence toward prior)
  - All heuristic weights, half-lives, and thresholds are configurable via EvidenceEngineConfig.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal, Mapping

EvidenceType = Literal[
    "official_verified",
    "moderator_verified_audit",
    "osm_tag",
    "regional_weather",
    "community_unverified",
    "structural_prior",
    "synthetic_fixture",
]

EvidenceStatus = Literal["sufficient", "limited", "insufficient_evidence"]
FactorStatus = Literal["observed", "stale", "conflicting", "missing"]

DEFAULT_FACTOR_HALF_LIFE_HOURS: dict[str, float] = {
    "accident_history": 8760.0,  # 365 days
    "road_surface": 720.0,       # 30 days
    "lighting": 4320.0,          # 180 days
    "weather": 2.0,              # 2 hours
    "flooding": 6.0,             # 6 hours
    "obstruction": 12.0,         # 12 hours
}

DEFAULT_TIER_RELIABILITY: dict[str, float] = {
    "official_verified": 0.92,
    "moderator_verified_audit": 0.80,
    "osm_tag": 0.72,
    "regional_weather": 0.70,
    "community_unverified": 0.35,
    "structural_prior": 0.20,
    "synthetic_fixture": 0.80,  # kept separate via is_synthetic=True
}

DEFAULT_FACTOR_WEIGHTS: dict[str, float] = {
    "accident_history": 0.35,
    "road_surface": 0.25,
    "lighting": 0.20,
    "weather": 0.20,
}


def _load_json_dict(env_name: str, default: dict[str, float]) -> dict[str, float]:
    raw = os.getenv(env_name, "").strip()
    if not raw:
        return dict(default)
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError(f"{env_name} must be a JSON object.")
    return {str(k): float(v) for k, v in parsed.items()}


@dataclass(frozen=True)
class EvidenceEngineConfig:
    """All tunable heuristic parameters for the Evidence Confidence Engine."""

    # Quality composite weights (must sum to 1.0)
    w_coverage: float = field(default_factory=lambda: float(os.getenv("EVIDENCE_W_COVERAGE", "0.35")))
    w_freshness: float = field(default_factory=lambda: float(os.getenv("EVIDENCE_W_FRESHNESS", "0.25")))
    w_reliability: float = field(default_factory=lambda: float(os.getenv("EVIDENCE_W_RELIABILITY", "0.25")))
    w_agreement: float = field(default_factory=lambda: float(os.getenv("EVIDENCE_W_AGREEMENT", "0.15")))

    # Risk & uncertainty priors
    missing_hazard_prior: float = field(default_factory=lambda: float(os.getenv("EVIDENCE_MISSING_PRIOR", "0.5")))
    conservative_prior_score: float = field(default_factory=lambda: float(os.getenv("EVIDENCE_CONSERVATIVE_SCORE", "40.0")))
    single_obs_agreement: float = 0.75  # Uncorroborated single observation never claims 1.0 agreement
    conflict_stddev_threshold: float = 0.22
    stale_freshness_threshold: float = 0.20

    # Evidence-status gates
    sufficient_confidence_min: float = 60.0
    sufficient_coverage_min: float = 0.50
    insufficient_confidence_max: float = 40.0
    insufficient_coverage_max: float = 0.25

    factor_weights: dict[str, float] = field(
        default_factory=lambda: _load_json_dict("EVIDENCE_FACTOR_WEIGHTS_JSON", DEFAULT_FACTOR_WEIGHTS)
    )
    factor_multipliers: dict[str, float] | None = None
    half_life_hours: dict[str, float] = field(
        default_factory=lambda: _load_json_dict("EVIDENCE_HALF_LIFE_HOURS_JSON", DEFAULT_FACTOR_HALF_LIFE_HOURS)
    )
    tier_reliability: dict[str, float] = field(
        default_factory=lambda: _load_json_dict("EVIDENCE_TIER_RELIABILITY_JSON", DEFAULT_TIER_RELIABILITY)
    )

    def __post_init__(self) -> None:
        q_sum = self.w_coverage + self.w_freshness + self.w_reliability + self.w_agreement
        if abs(q_sum - 1.0) > 1e-3:
            raise ValueError(f"Evidence quality weights must sum to 1.0 (got {q_sum:.4f}).")
        f_sum = sum(self.factor_weights.values())
        if abs(f_sum - 1.0) > 1e-3:
            raise ValueError(f"Factor weights must sum to 1.0 (got {f_sum:.4f}).")
        if not (0.0 <= self.missing_hazard_prior <= 1.0):
            raise ValueError("missing_hazard_prior must be in [0, 1].")
        if not (0.0 <= self.conservative_prior_score <= 100.0):
            raise ValueError("conservative_prior_score must be in [0, 100].")


@dataclass(frozen=True)
class EvidenceObservation:
    """Single validated observation linked to a directed road edge & factor."""

    factor: str
    value: float  # normalized hazard severity in [0, 1] (0 = observed low hazard, 1 = high hazard)
    source_id: str
    evidence_type: EvidenceType = "osm_tag"
    observed_at: str | None = None
    expires_at: str | None = None
    reliability: float | None = None  # optional override in [0, 1]; otherwise derived from tier
    is_synthetic: bool = False
    is_expired: bool = False

    def __post_init__(self) -> None:
        if not self.factor or not str(self.factor).strip():
            raise ValueError("factor must be a non-empty string.")
        if not isinstance(self.value, (int, float)) or not math.isfinite(self.value) or not (0.0 <= self.value <= 1.0):
            raise ValueError(f"Observation value for '{self.factor}' must be in [0, 1] (got {self.value!r}).")
        if self.reliability is not None:
            if (
                not isinstance(self.reliability, (int, float))
                or not math.isfinite(self.reliability)
                or not (0.0 <= self.reliability <= 1.0)
            ):
                raise ValueError(f"Observation reliability must be in [0, 1] (got {self.reliability!r}).")
        if not self.source_id or not str(self.source_id).strip():
            raise ValueError("source_id must be a non-empty string.")


@dataclass(frozen=True)
class QualityComponents:
    coverage: float
    freshness: float
    source_reliability: float
    agreement: float


@dataclass(frozen=True)
class FactorEvidenceAssessment:
    factor: str
    status: FactorStatus
    weight: float
    effective_hazard: float
    observed_count: int
    stale_count: int
    has_conflict: bool
    value_min: float | None
    value_max: float | None
    freshness: float
    source_reliability: float
    agreement: float
    is_synthetic: bool
    sources: tuple[str, ...]
    latest_observed_at: str | None
    explanation: str


@dataclass(frozen=True)
class EdgeEvidenceAssessment:
    edge_id: str
    base_safety_score: float
    evidence_confidence_score: float
    uncertainty_adjusted_score: float
    evidence_status: EvidenceStatus
    components: QualityComponents
    has_synthetic_data: bool
    conflict_factors: tuple[str, ...]
    missing_factors: tuple[str, ...]
    stale_factors: tuple[str, ...]
    factors: tuple[FactorEvidenceAssessment, ...]
    explanation: str


@dataclass(frozen=True)
class RouteEvidenceSummary:
    base_safety_score: float
    evidence_confidence_score: float
    uncertainty_adjusted_score: float
    evidence_status: EvidenceStatus
    components: QualityComponents
    unknown_distance_share: float
    has_synthetic_data: bool
    conflict_count: int
    missing_factors: tuple[str, ...]
    stale_factors: tuple[str, ...]
    conflicting_factors: tuple[str, ...]
    source_ids: tuple[str, ...]
    structured_explanations: tuple[dict[str, object], ...]
    disclaimer: str = (
        "Heuristic evidence-aware risk proxy — not a validated crash probability or ML prediction."
    )


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(value)))


def _parse_utc(ts: str | None) -> datetime | None:
    if not ts:
        return None
    text = str(ts).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_freshness(
    obs: EvidenceObservation,
    *,
    half_life_hours: float,
    reference_time: datetime,
) -> tuple[float, bool]:
    """Compute exponential freshness decay in [0, 1] and stale/expired flag."""
    if obs.is_expired:
        return (0.0, True)
    exp_dt = _parse_utc(obs.expires_at)
    if exp_dt is not None and exp_dt < reference_time:
        return (0.0, True)

    obs_dt = _parse_utc(obs.observed_at)
    if obs_dt is None:
        # Unknown observation timestamp receives cautious half freshness rather than 1.0
        return (0.50, False)

    age_hours = max(0.0, (reference_time - obs_dt).total_seconds() / 3600.0)
    hl = max(0.1, float(half_life_hours))
    decay = math.exp(-age_hours * math.log(2.0) / hl)
    return (_clamp(decay), False)


def _stddev(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    var = sum((v - mean) ** 2 for v in values) / len(values)
    return math.sqrt(max(0.0, var))


def _classify_status(
    confidence: float,
    coverage: float,
    has_conflict: bool,
    cfg: EvidenceEngineConfig,
) -> EvidenceStatus:
    if confidence < cfg.insufficient_confidence_max or coverage < cfg.insufficient_coverage_max:
        return "insufficient_evidence"
    if confidence >= cfg.sufficient_confidence_min and coverage >= cfg.sufficient_coverage_min and not has_conflict:
        return "sufficient"
    return "limited"


def evaluate_edge_evidence(
    edge_id: str,
    observations: list[EvidenceObservation],
    *,
    config: EvidenceEngineConfig | None = None,
    reference_time: datetime | None = None,
    nighttime: bool = False,
) -> EdgeEvidenceAssessment:
    """Evaluate all observations for a single directed edge deterministically."""
    cfg = config or EvidenceEngineConfig()
    ref = reference_time or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    else:
        ref = ref.astimezone(timezone.utc)

    by_factor: dict[str, list[EvidenceObservation]] = {}
    for obs in observations:
        by_factor.setdefault(obs.factor, []).append(obs)

    factor_assessments: list[FactorEvidenceAssessment] = []
    missing_factors: list[str] = []
    stale_factors: list[str] = []
    conflict_factors: list[str] = []

    weighted_hazard_sum = 0.0
    covered_weight = 0.0
    fresh_num = 0.0
    rel_num = 0.0
    agree_num = 0.0
    has_synthetic = False

    for factor, weight in cfg.factor_weights.items():
        obs_list = by_factor.get(factor, [])
        if not obs_list:
            missing_factors.append(factor)
            factor_assessments.append(
                FactorEvidenceAssessment(
                    factor=factor,
                    status="missing",
                    weight=weight,
                    effective_hazard=cfg.missing_hazard_prior,
                    observed_count=0,
                    stale_count=0,
                    has_conflict=False,
                    value_min=None,
                    value_max=None,
                    freshness=0.0,
                    source_reliability=0.0,
                    agreement=0.0,
                    is_synthetic=False,
                    sources=(),
                    latest_observed_at=None,
                    explanation=f"No valid observations for {factor}; neutral prior ({cfg.missing_hazard_prior:.2f}) applied (not zero risk).",
                )
            )
            weighted_hazard_sum += weight * cfg.missing_hazard_prior
            continue

        hl = cfg.half_life_hours.get(factor, 720.0)
        valid_entries: list[tuple[EvidenceObservation, float, float]] = []
        stale_count = 0
        latest_ts: str | None = None
        latest_dt: datetime | None = None

        for obs in obs_list:
            f_val, is_expired = compute_freshness(obs, half_life_hours=hl, reference_time=ref)
            r_val = (
                float(obs.reliability)
                if obs.reliability is not None
                else float(cfg.tier_reliability.get(obs.evidence_type, 0.5))
            )
            if obs.is_synthetic or obs.evidence_type == "synthetic_fixture":
                has_synthetic = True
            odt = _parse_utc(obs.observed_at)
            if odt is not None and (latest_dt is None or odt > latest_dt):
                latest_dt = odt
                latest_ts = obs.observed_at
            if is_expired or f_val < cfg.stale_freshness_threshold:
                stale_count += 1
            else:
                valid_entries.append((obs, f_val, r_val))

        if not valid_entries:
            # All observations exist but are expired/stale — do NOT treat as observed low-risk!
            stale_factors.append(factor)
            sources = tuple(sorted({o.source_id for o in obs_list}))
            factor_assessments.append(
                FactorEvidenceAssessment(
                    factor=factor,
                    status="stale",
                    weight=weight,
                    effective_hazard=cfg.missing_hazard_prior,
                    observed_count=0,
                    stale_count=stale_count,
                    has_conflict=False,
                    value_min=None,
                    value_max=None,
                    freshness=0.0,
                    source_reliability=0.0,
                    agreement=0.0,
                    is_synthetic=any(o.is_synthetic for o in obs_list),
                    sources=sources,
                    latest_observed_at=latest_ts,
                    explanation=f"All {stale_count} {factor} observation(s) are stale or expired; prior ({cfg.missing_hazard_prior:.2f}) applied.",
                )
            )
            weighted_hazard_sum += weight * cfg.missing_hazard_prior
            continue

        # Aggregate valid observations weighted by reliability * freshness
        vals = [o.value for o, _f, _r in valid_entries]
        w_sum = sum(max(1e-6, f * r) for _o, f, r in valid_entries)
        raw_hazard = sum(o.value * max(1e-6, f * r) for o, f, r in valid_entries) / w_sum
        mult = 1.0
        if cfg.factor_multipliers and factor in cfg.factor_multipliers:
            mult = max(0.0, float(cfg.factor_multipliers[factor]))
        eff_hazard = _clamp(
            raw_hazard * 0.45 * mult if (factor == "lighting" and not nighttime) else raw_hazard * mult
        )
        avg_fresh = sum(f for _o, f, _r in valid_entries) / len(valid_entries)
        avg_rel = sum(r for _o, _f, r in valid_entries) / len(valid_entries)

        if len(vals) >= 2:
            sd = _stddev(vals)
            agree = _clamp(1.0 - min(1.0, 2.0 * sd))
            has_conflict = sd >= cfg.conflict_stddev_threshold
        else:
            agree = cfg.single_obs_agreement
            has_conflict = False

        if has_conflict:
            conflict_factors.append(factor)
            f_status: FactorStatus = "conflicting"
            expl = (
                f"Conflicting {factor} observations ({min(vals):.2f}–{max(vals):.2f}) from "
                f"{len(valid_entries)} source(s); agreement reduced to {agree:.2f}."
            )
        else:
            f_status = "observed"
            tag_syn = " (synthetic)" if any(o.is_synthetic for o, _f, _r in valid_entries) else ""
            expl = (
                f"Observed {factor}{tag_syn}: hazard {eff_hazard:.2f} "
                f"(freshness {avg_fresh:.2f}, reliability {avg_rel:.2f}, agreement {agree:.2f})."
            )

        covered_weight += weight
        fresh_num += weight * avg_fresh
        rel_num += weight * avg_rel
        agree_num += weight * agree
        weighted_hazard_sum += weight * _clamp(eff_hazard)

        factor_assessments.append(
            FactorEvidenceAssessment(
                factor=factor,
                status=f_status,
                weight=weight,
                effective_hazard=_clamp(eff_hazard),
                observed_count=len(valid_entries),
                stale_count=stale_count,
                has_conflict=has_conflict,
                value_min=round(min(vals), 3),
                value_max=round(max(vals), 3),
                freshness=round(avg_fresh, 3),
                source_reliability=round(avg_rel, 3),
                agreement=round(agree, 3),
                is_synthetic=any(o.is_synthetic for o, _f, _r in valid_entries),
                sources=tuple(sorted({o.source_id for o, _f, _r in valid_entries})),
                latest_observed_at=latest_ts,
                explanation=expl,
            )
        )

    coverage = _clamp(covered_weight)
    avg_freshness = _clamp(fresh_num / covered_weight) if covered_weight > 0 else 0.0
    avg_reliability = _clamp(rel_num / covered_weight) if covered_weight > 0 else 0.0
    avg_agreement = _clamp(agree_num / covered_weight) if covered_weight > 0 else 0.0

    quality_score = _clamp(
        cfg.w_coverage * coverage
        + cfg.w_freshness * avg_freshness
        + cfg.w_reliability * avg_reliability
        + cfg.w_agreement * avg_agreement
    )
    confidence = round(quality_score * 100.0, 1)
    base_safety = round(_clamp(1.0 - weighted_hazard_sum) * 100.0, 1)
    uncertainty_adjusted = round(
        _clamp(
            (base_safety * quality_score + cfg.conservative_prior_score * (1.0 - quality_score)) / 100.0
        )
        * 100.0,
        1,
    )
    ev_status = _classify_status(confidence, coverage, bool(conflict_factors), cfg)
    # Never let high freshness/reliability on a single sparse factor (e.g., city-wide weather at 20% coverage)
    # display a misleadingly high confidence score when overall evidence is insufficient.
    if ev_status == "insufficient_evidence" and coverage < cfg.insufficient_coverage_max:
        confidence = round(min(confidence, max(0.0, cfg.insufficient_confidence_max - 0.1)), 1)
        effective_q = confidence / 100.0
        uncertainty_adjusted = round(
            _clamp(
                (base_safety * effective_q + cfg.conservative_prior_score * (1.0 - effective_q)) / 100.0
            )
            * 100.0,
            1,
        )

    summary_parts = [f"status={ev_status}", f"coverage={coverage * 100:.0f}%"]
    if missing_factors:
        summary_parts.append(f"missing={','.join(missing_factors)}")
    if stale_factors:
        summary_parts.append(f"stale={','.join(stale_factors)}")
    if conflict_factors:
        summary_parts.append(f"conflict={','.join(conflict_factors)}")

    return EdgeEvidenceAssessment(
        edge_id=edge_id,
        base_safety_score=base_safety,
        evidence_confidence_score=confidence,
        uncertainty_adjusted_score=uncertainty_adjusted,
        evidence_status=ev_status,
        components=QualityComponents(
            coverage=round(coverage, 3),
            freshness=round(avg_freshness, 3),
            source_reliability=round(avg_reliability, 3),
            agreement=round(avg_agreement, 3),
        ),
        has_synthetic_data=has_synthetic,
        conflict_factors=tuple(conflict_factors),
        missing_factors=tuple(missing_factors),
        stale_factors=tuple(stale_factors),
        factors=tuple(factor_assessments),
        explanation="; ".join(summary_parts),
    )


def evaluate_route_evidence(
    edge_assessments: list[tuple[EdgeEvidenceAssessment, float, float]],
    *,
    config: EvidenceEngineConfig | None = None,
) -> RouteEvidenceSummary:
    """Aggregate edge assessments weighted by travel_min.

    Each tuple is (EdgeEvidenceAssessment, travel_min, length_m).
    """
    cfg = config or EvidenceEngineConfig()
    if not edge_assessments:
        return RouteEvidenceSummary(
            base_safety_score=round((1.0 - cfg.missing_hazard_prior) * 100.0, 1),
            evidence_confidence_score=0.0,
            uncertainty_adjusted_score=round(cfg.conservative_prior_score, 1),
            evidence_status="insufficient_evidence",
            components=QualityComponents(0.0, 0.0, 0.0, 0.0),
            unknown_distance_share=1.0,
            has_synthetic_data=False,
            conflict_count=0,
            missing_factors=tuple(cfg.factor_weights.keys()),
            stale_factors=(),
            conflicting_factors=(),
            source_ids=(),
            structured_explanations=(
                {
                    "code": "NO_EDGES",
                    "message": "No road segments provided; cannot produce a meaningful risk estimate.",
                },
            ),
        )

    total_time = sum(max(0.0, t) for _a, t, _l in edge_assessments)
    total_len = sum(max(0.0, l) for _a, _t, l in edge_assessments)
    denom_t = total_time if total_time > 0 else float(len(edge_assessments))

    def wt(t: float) -> float:
        return (t / denom_t) if total_time > 0 else (1.0 / denom_t)

    base_s = sum(a.base_safety_score * wt(t) for a, t, _l in edge_assessments)
    conf_s = sum(a.evidence_confidence_score * wt(t) for a, t, _l in edge_assessments)
    unc_s = sum(a.uncertainty_adjusted_score * wt(t) for a, t, _l in edge_assessments)

    cov = sum(a.components.coverage * wt(t) for a, t, _l in edge_assessments)
    fresh = sum(a.components.freshness * wt(t) for a, t, _l in edge_assessments)
    rel = sum(a.components.source_reliability * wt(t) for a, t, _l in edge_assessments)
    agree = sum(a.components.agreement * wt(t) for a, t, _l in edge_assessments)

    # Share of route distance where coverage < 0.50 (unknown/sparse road share)
    if total_len > 0:
        unknown_len = sum(l for a, _t, l in edge_assessments if a.components.coverage < 0.50)
        unknown_share = _clamp(unknown_len / total_len)
    else:
        unknown_share = _clamp(1.0 - cov)

    missing_set: set[str] = set()
    stale_set: set[str] = set()
    conflict_set: set[str] = set()
    source_set: set[str] = set()
    has_syn = False
    conflict_edges = 0

    for a, _t, _l in edge_assessments:
        missing_set.update(a.missing_factors)
        stale_set.update(a.stale_factors)
        conflict_set.update(a.conflict_factors)
        if a.conflict_factors:
            conflict_edges += 1
        if a.has_synthetic_data:
            has_syn = True
        for f in a.factors:
            source_set.update(f.sources)

    status = _classify_status(conf_s, cov, bool(conflict_set), cfg)

    explanations: list[dict[str, object]] = []
    if status == "insufficient_evidence":
        explanations.append(
            {
                "code": "INSUFFICIENT_EVIDENCE",
                "message": (
                    f"Evidence confidence ({conf_s:.0f}/100) or coverage ({cov * 100:.0f}%) "
                    "is too low to produce a reliable risk comparison."
                ),
            }
        )
    if missing_set:
        explanations.append(
            {
                "code": "MISSING_FACTORS",
                "factors": sorted(missing_set),
                "message": (
                    f"Unobserved factors ({', '.join(sorted(missing_set))}) use neutral prior "
                    f"{cfg.missing_hazard_prior:.2f} — never assumed zero risk."
                ),
            }
        )
    if stale_set:
        explanations.append(
            {
                "code": "STALE_OBSERVATIONS",
                "factors": sorted(stale_set),
                "message": f"Stale/expired observations detected for: {', '.join(sorted(stale_set))}.",
            }
        )
    if conflict_set:
        explanations.append(
            {
                "code": "CONFLICTING_REPORTS",
                "factors": sorted(conflict_set),
                "message": (
                    f"Conflicting observations on {conflict_edges} segment(s) "
                    f"({', '.join(sorted(conflict_set))}) reduced agreement score."
                ),
            }
        )
    if has_syn:
        explanations.append(
            {
                "code": "SYNTHETIC_DATA_PRESENT",
                "message": "Includes synthetic demo fixture observations (not real-world measurements).",
            }
        )

    return RouteEvidenceSummary(
        base_safety_score=round(_clamp(base_s, 0.0, 100.0), 1),
        evidence_confidence_score=round(_clamp(conf_s, 0.0, 100.0), 1),
        uncertainty_adjusted_score=round(_clamp(unc_s, 0.0, 100.0), 1),
        evidence_status=status,
        components=QualityComponents(
            coverage=round(_clamp(cov), 3),
            freshness=round(_clamp(fresh), 3),
            source_reliability=round(_clamp(rel), 3),
            agreement=round(_clamp(agree), 3),
        ),
        unknown_distance_share=round(unknown_share, 3),
        has_synthetic_data=has_syn,
        conflict_count=conflict_edges,
        missing_factors=tuple(sorted(missing_set)),
        stale_factors=tuple(sorted(stale_set)),
        conflicting_factors=tuple(sorted(conflict_set)),
        source_ids=tuple(sorted(source_set)),
        structured_explanations=tuple(explanations),
    )
