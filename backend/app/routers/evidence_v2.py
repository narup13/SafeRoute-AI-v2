"""POST /api/v2/evidence/evaluate — deterministic Evidence Confidence Engine endpoint."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from app.risk.evidence_engine import (
    EvidenceEngineConfig,
    EvidenceObservation,
    EvidenceType,
    evaluate_edge_evidence,
)

router = APIRouter(prefix="/v2/evidence", tags=["evidence-v2"])


class ObservationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    factor: str = Field(..., min_length=1, max_length=64)
    value: float = Field(..., ge=0.0, le=1.0)
    source_id: str = Field(..., min_length=1, max_length=128)
    evidence_type: EvidenceType = "osm_tag"
    observed_at: str | None = None
    expires_at: str | None = None
    reliability: float | None = Field(default=None, ge=0.0, le=1.0)
    is_synthetic: bool = False
    is_expired: bool = False


class EvaluateEdgeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    edge_id: str = Field(..., min_length=1, max_length=128)
    observations: list[ObservationInput] = Field(default_factory=list)
    nighttime: bool = False
    reference_time: datetime | None = None


@router.post("/evaluate")
def post_evaluate_edge_evidence(payload: EvaluateEdgeRequest) -> dict[str, Any]:
    try:
        obs = [
            EvidenceObservation(
                factor=o.factor,
                value=o.value,
                source_id=o.source_id,
                evidence_type=o.evidence_type,
                observed_at=o.observed_at,
                expires_at=o.expires_at,
                reliability=o.reliability,
                is_synthetic=o.is_synthetic,
                is_expired=o.is_expired,
            )
            for o in payload.observations
        ]
        result = evaluate_edge_evidence(
            payload.edge_id,
            obs,
            config=EvidenceEngineConfig(),
            reference_time=payload.reference_time,
            nighttime=payload.nighttime,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_EVIDENCE_INPUT", "message": str(exc)},
        ) from exc

    return {
        "edge_id": result.edge_id,
        "base_safety_score": result.base_safety_score,
        "evidence_confidence_score": result.evidence_confidence_score,
        "uncertainty_adjusted_score": result.uncertainty_adjusted_score,
        "evidence_status": result.evidence_status,
        "components": {
            "coverage": result.components.coverage,
            "freshness": result.components.freshness,
            "source_reliability": result.components.source_reliability,
            "agreement": result.components.agreement,
        },
        "has_synthetic_data": result.has_synthetic_data,
        "conflict_factors": list(result.conflict_factors),
        "missing_factors": list(result.missing_factors),
        "stale_factors": list(result.stale_factors),
        "factors": [
            {
                "factor": f.factor,
                "status": f.status,
                "weight": f.weight,
                "effective_hazard": round(f.effective_hazard, 3),
                "observed_count": f.observed_count,
                "stale_count": f.stale_count,
                "has_conflict": f.has_conflict,
                "value_min": f.value_min,
                "value_max": f.value_max,
                "freshness": f.freshness,
                "source_reliability": f.source_reliability,
                "agreement": f.agreement,
                "is_synthetic": f.is_synthetic,
                "sources": list(f.sources),
                "latest_observed_at": f.latest_observed_at,
                "explanation": f.explanation,
            }
            for f in result.factors
        ],
        "explanation": result.explanation,
        "disclaimer": "Heuristic evidence-aware risk proxy — not a validated probability or ML prediction.",
    }
