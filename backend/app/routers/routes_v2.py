"""POST /api/v2/routes/plan — Road-segment-level risk-aware routing endpoint (Phase 2)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field

from app.config import settings
from app.risk.carre import FactorEvidence, is_nighttime
from app.risk.mobility_profiles import get_mobility_profile, list_mobility_profiles
from app.routing.engine import snap_to_nearest_node
from app.routing.risk_router import (
    RiskCostConfig,
    RiskRouteCandidate,
    explain_mode_differences,
    plan_risk_aware_routes,
)
from app.schemas.contracts import Coordinate, TravelMode
from app.services.compare_service import _check_pilot_bounds
from app.services.hazard_trust import build_hazard_evidence_overlay

router = APIRouter(prefix="/v2/routes", tags=["routes-v2"])


class RiskCostConfigInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    alpha_balanced: float = Field(default=1.5, ge=0.0, le=50.0)
    beta_balanced: float = Field(default=0.4, ge=0.0, le=20.0)
    alpha_lower_risk: float = Field(default=4.5, ge=0.0, le=50.0)
    beta_lower_risk: float = Field(default=0.8, ge=0.0, le=20.0)
    detour_cap_time: float = Field(default=0.25, ge=0.0, le=1.0)
    detour_cap_distance: float = Field(default=0.40, ge=0.0, le=1.5)


class RoutePlanV2Request(BaseModel):
    model_config = ConfigDict(extra="forbid")

    origin: Coordinate
    destination: Coordinate
    mode: TravelMode = "drive"
    detour_cap: float = Field(default=0.25, ge=0.0, le=0.75)
    departure_time: datetime | None = None
    scenario: Literal["default", "limited_evidence"] = "default"
    cost_config: RiskCostConfigInput | None = None
    profile_weights: dict[str, float] | None = None
    compare_modes: bool = False
    use_dijkstra: bool = False


class CompareModesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    origin: Coordinate
    destination: Coordinate
    detour_cap: float = Field(default=0.25, ge=0.0, le=0.75)
    departure_time: datetime | None = None
    scenario: Literal["default", "limited_evidence"] = "default"


@router.get("/profiles")
def get_mobility_profiles() -> dict[str, Any]:
    """Return documented, configurable travel-mode risk profiles and unvalidated assumptions."""
    return {
        "profiles": list_mobility_profiles(),
        "disclaimer": (
            "All travel-mode weights and hazard sensitivity multipliers are documented heuristic defaults — "
            "NOT empirically calibrated probabilities or validated crash-reduction models."
        ),
    }


def _serialize_route(r: RiskRouteCandidate) -> dict[str, Any]:
    s = r.evidence_summary
    # Sort top risky/uncertain segments for concise explainable breakdown
    top_segments = sorted(
        r.segments,
        key=lambda seg: seg.risk * max(seg.travel_min, 0.1) + seg.uncertainty * 0.3,
        reverse=True,
    )[:5]
    return {
        "route_id": f"v2-{r.kind}-{len(r.edge_keys)}-{int(round(r.distance_km * 1000))}",
        "kind": r.kind,
        "label": r.label,
        "algorithm": r.algorithm,
        "geometry": {"type": "LineString", "coordinates": r.coordinates},
        "travel_min": r.travel_min,
        "distance_km": r.distance_km,
        "exposure_risk_min": r.exposure_risk_min,
        "uncertainty_exposure_min": r.uncertainty_exposure_min,
        "weighted_cost": r.weighted_cost,
        "alpha_used": r.alpha_used,
        "beta_used": r.beta_used,
        "score": s.base_safety_score,
        "confidence": s.evidence_confidence_score,
        "eligible_within_cap": r.eligible_within_cap,
        "risk_estimate_uncertain": s.evidence_status == "insufficient_evidence",
        "overhead_min": r.overhead_time_min,
        "overhead_pct": r.overhead_time_pct,
        "overhead_dist_km": r.overhead_dist_km,
        "overhead_dist_pct": r.overhead_dist_pct,
        "edge_ids": [seg.edge_id for seg in r.segments],
        "missing_factors": list(s.missing_factors),
        "evidence_summary": {
            "base_safety_score": s.base_safety_score,
            "evidence_confidence_score": s.evidence_confidence_score,
            "uncertainty_adjusted_score": s.uncertainty_adjusted_score,
            "evidence_status": s.evidence_status,
            "components": {
                "coverage": s.components.coverage,
                "freshness": s.components.freshness,
                "source_reliability": s.components.source_reliability,
                "agreement": s.components.agreement,
            },
            "unknown_distance_share": s.unknown_distance_share,
            "has_synthetic_data": s.has_synthetic_data,
            "conflict_count": s.conflict_count,
            "missing_factors": list(s.missing_factors),
            "stale_factors": list(s.stale_factors),
            "conflicting_factors": list(s.conflicting_factors),
            "source_ids": list(s.source_ids),
            "structured_explanations": list(s.structured_explanations),
            "disclaimer": s.disclaimer,
        },
        "risk_breakdown": [
            {
                "edge_id": seg.edge_id,
                "name": seg.name,
                "length_m": seg.length_m,
                "travel_min": seg.travel_min,
                "risk": seg.risk,
                "uncertainty": seg.uncertainty,
                "evidence_confidence_score": seg.evidence_confidence_score,
                "evidence_status": seg.evidence_status,
                "missing_factors": list(seg.missing_factors),
                "stale_factors": list(seg.stale_factors),
                "conflict_factors": list(seg.conflict_factors),
            }
            for seg in top_segments
        ],
    }


@router.post("/plan")
def post_plan_risk_aware_routes(request: Request, payload: RoutePlanV2Request) -> dict[str, Any]:
    walk_snap = getattr(request.app.state, "walk_snapshot", None)
    snapshot = walk_snap if (payload.mode == "walk" and walk_snap is not None) else request.app.state.snapshot
    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "GRAPH_NOT_READY", "message": "Road graph snapshot is not loaded."},
        )

    # Reuse pilot boundary validation from compare_service
    try:
        _check_pilot_bounds(payload.origin, "Origin", settings, snapshot)
        _check_pilot_bounds(payload.destination, "Destination", settings, snapshot)
    except Exception as exc:
        code = getattr(exc, "code", "OUT_OF_PILOT_AREA")
        msg = getattr(exc, "message", str(exc))
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": code, "message": msg},
        ) from exc

    snap_orig = snap_to_nearest_node(
        snapshot.graph, payload.origin.lat, payload.origin.lon, settings.max_snap_distance_m
    )
    snap_dest = snap_to_nearest_node(
        snapshot.graph, payload.destination.lat, payload.destination.lon, settings.max_snap_distance_m
    )
    if snap_orig is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "ORIGIN_TOO_FAR", "message": "Origin pin is too far from any modeled road node."},
        )
    if snap_dest is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "DESTINATION_TOO_FAR", "message": "Destination pin is too far from any modeled road node."},
        )
    origin_node, _ = snap_orig
    dest_node, _ = snap_dest
    if origin_node == dest_node:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "SAME_ORIGIN_DESTINATION", "message": "Origin and destination snap to the same junction."},
        )

    use_limited = payload.scenario == "limited_evidence"
    base_evidence = snapshot.limited_evidence_by_edge if use_limited else snapshot.evidence_by_edge
    weather_service = getattr(request.app.state, "weather_service", None)
    weather_snapshot = weather_service.get_current() if (weather_service and not use_limited) else None

    if weather_snapshot is not None and weather_snapshot.status in ("live", "stale") and weather_snapshot.hazard_value is not None:
        live_ev = FactorEvidence(
            factor="weather",
            value=weather_snapshot.hazard_value,
            quality=weather_snapshot.quality,
            is_expired=False,
            is_synthetic=False,
            observed_at=weather_snapshot.observed_at,
            expires_at=weather_snapshot.expires_at,
            source_id=weather_snapshot.source_id,
        )
        evidence_map = {eid: {**fmap, "weather": live_ev} for eid, fmap in base_evidence.items()}
    else:
        evidence_map = {eid: dict(fmap) for eid, fmap in base_evidence.items()}

    # Phase 4: Overlay verified / disputed / credible provisional hazards (resolved & expired skipped)
    hazard_store = getattr(request.app.state, "hazard_store", None)
    provisional_warnings: list[dict[str, Any]] = []
    if hazard_store is not None and not use_limited:
        active_hazards = hazard_store.list_active_for_routing()
        hz_overlay, provisional_warnings = build_hazard_evidence_overlay(active_hazards)
        for edge_id, fmap in hz_overlay.items():
            merged = dict(evidence_map.get(edge_id, {}))
            for factor, ev in fmap.items():
                existing = merged.get(factor)
                if existing is None or (existing.value or 0.0) < (ev.value or 0.0):
                    merged[factor] = ev
            evidence_map[edge_id] = merged

    try:
        active_profile = get_mobility_profile(
            payload.mode,
            factor_weights_override=payload.profile_weights,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_PROFILE_WEIGHTS", "message": str(exc)},
        ) from exc

    if payload.cost_config is not None:
        cfg = RiskCostConfig(
            alpha_balanced=payload.cost_config.alpha_balanced,
            beta_balanced=payload.cost_config.beta_balanced,
            alpha_lower_risk=payload.cost_config.alpha_lower_risk,
            beta_lower_risk=payload.cost_config.beta_lower_risk,
            detour_cap_time=payload.cost_config.detour_cap_time,
            detour_cap_distance=payload.cost_config.detour_cap_distance,
        )
    else:
        cfg = RiskCostConfig(
            alpha_balanced=active_profile.default_alpha_balanced,
            beta_balanced=active_profile.default_beta_balanced,
            alpha_lower_risk=active_profile.default_alpha_lower_risk,
            beta_lower_risk=active_profile.default_beta_lower_risk,
            detour_cap_time=payload.detour_cap,
        )

    night = is_nighttime(payload.departure_time)
    result = plan_risk_aware_routes(
        snapshot.graph,
        evidence_map,
        origin_node,
        dest_node,
        mode=payload.mode,
        nighttime=night,
        cost_config=cfg,
        profile=active_profile,
        use_dijkstra=payload.use_dijkstra,
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "NO_ROUTE_FOUND",
                "message": f"No accessible {payload.mode.replace('_', '-')} route found between the selected pins.",
            },
        )

    u_orig = snapshot.graph.nodes[origin_node]
    u_dest = snapshot.graph.nodes[dest_node]
    meta = snapshot.snapshot_meta
    is_syn = bool(meta.get("is_synthetic", True))

    return {
        "disclaimer": (
            "Heuristic evidence-aware routing estimates only — NOT validated probabilities "
            "or claims of real-world accident reduction."
        ),
        "algorithm": result.algorithm,
        "data_mode": "demo" if is_syn else "observed",
        "is_synthetic": is_syn,
        "is_nighttime_weighting": night,
        "snapshot": {
            "id": str(meta["id"]),
            "graph_version": str(meta["graph_version"]),
            "evidence_version": str(meta["evidence_version"]),
            "created_at": str(meta["created_at"]),
            "model_version": str(meta.get("model_version", settings.model_version)),
            "data_mode": "demo" if is_syn else "observed",
            "is_synthetic": is_syn,
        },
        "snapped_origin": {"lat": float(u_orig["lat"]), "lon": float(u_orig["lon"])},
        "snapped_destination": {"lat": float(u_dest["lat"]), "lon": float(u_dest["lon"])},
        "recommended_alternative": result.recommended_alternative,
        "cost_config": {
            "alpha_balanced": cfg.alpha_balanced,
            "beta_balanced": cfg.beta_balanced,
            "alpha_lower_risk": cfg.alpha_lower_risk,
            "beta_lower_risk": cfg.beta_lower_risk,
            "detour_cap_time": cfg.detour_cap_time,
            "detour_cap_distance": cfg.detour_cap_distance,
        },
        "routes": [
            _serialize_route(result.routes["fastest"]),
            _serialize_route(result.routes["balanced"]),
            _serialize_route(result.routes["lower_estimated_risk"]),
            _serialize_route(result.routes["shortest_distance"]),
        ],
        "baseline_comparisons": [
            {
                "candidate_kind": c.candidate_kind,
                "baseline_kind": c.baseline_kind,
                "time_delta_min": c.time_delta_min,
                "time_delta_pct": c.time_delta_pct,
                "distance_delta_km": c.distance_delta_km,
                "distance_delta_pct": c.distance_delta_pct,
                "exposure_delta_risk_min": c.exposure_delta_risk_min,
                "exposure_delta_pct": c.exposure_delta_pct,
                "confidence_delta": c.confidence_delta,
                "unknown_distance_share_delta": c.unknown_distance_share_delta,
                "note": c.note,
            }
            for c in result.baseline_comparisons
        ],
        "warnings": list(result.warnings),
        "provisional_warnings": provisional_warnings,
        "mode_profile": active_profile.to_dict(),
        "mode_explanations": (
            _compute_cross_mode_explanations(
                request, payload.origin, payload.destination, payload.detour_cap, night, payload.scenario
            )
            if payload.compare_modes
            else None
        ),
    }


def _compute_cross_mode_explanations(
    request: Request,
    origin: Coordinate,
    destination: Coordinate,
    detour_cap: float,
    night: bool,
    scenario: str,
) -> list[dict[str, Any]]:
    drive_snap = request.app.state.snapshot
    walk_snap = getattr(request.app.state, "walk_snapshot", None)
    weather_service = getattr(request.app.state, "weather_service", None)
    use_limited = scenario == "limited_evidence"
    weather_snapshot = weather_service.get_current() if (weather_service and not use_limited) else None

    plans: dict[str, Any] = {}
    evidence_for_explain: dict[str, dict[str, FactorEvidence]] = {}

    for m in ("drive", "two_wheeler", "walk"):
        snap = walk_snap if (m == "walk" and walk_snap is not None) else drive_snap
        if snap is None:
            plans[m] = None
            continue
        so = snap_to_nearest_node(snap.graph, origin.lat, origin.lon, settings.max_snap_distance_m)
        sd = snap_to_nearest_node(snap.graph, destination.lat, destination.lon, settings.max_snap_distance_m)
        if so is None or sd is None or so[0] == sd[0]:
            plans[m] = None
            continue
        base_ev = snap.limited_evidence_by_edge if use_limited else snap.evidence_by_edge
        if weather_snapshot is not None and weather_snapshot.status in ("live", "stale") and weather_snapshot.hazard_value is not None:
            live_ev = FactorEvidence(
                factor="weather",
                value=weather_snapshot.hazard_value,
                quality=weather_snapshot.quality,
                is_expired=False,
                is_synthetic=False,
                observed_at=weather_snapshot.observed_at,
                expires_at=weather_snapshot.expires_at,
                source_id=weather_snapshot.source_id,
            )
            ev_map = {eid: {**fmap, "weather": live_ev} for eid, fmap in base_ev.items()}
        else:
            ev_map = base_ev
        prof = get_mobility_profile(m)
        cfg = RiskCostConfig(
            alpha_balanced=prof.default_alpha_balanced,
            beta_balanced=prof.default_beta_balanced,
            alpha_lower_risk=prof.default_alpha_lower_risk,
            beta_lower_risk=prof.default_beta_lower_risk,
            detour_cap_time=detour_cap,
        )
        plans[m] = plan_risk_aware_routes(
            snap.graph, ev_map, so[0], sd[0], mode=m, nighttime=night, cost_config=cfg, profile=prof
        )
        if m == "drive" or not evidence_for_explain:
            evidence_for_explain = ev_map

    return explain_mode_differences(plans, evidence_for_explain)


@router.post("/compare-modes")
def post_compare_modes(request: Request, payload: CompareModesRequest) -> dict[str, Any]:
    """Compare Car, Motorcycle, and Pedestrian route recommendations and explain factor differences."""
    snapshot = request.app.state.snapshot
    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "GRAPH_NOT_READY", "message": "Road graph snapshot is not loaded."},
        )
    try:
        _check_pilot_bounds(payload.origin, "Origin", settings, snapshot)
        _check_pilot_bounds(payload.destination, "Destination", settings, snapshot)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": getattr(exc, "code", "OUT_OF_PILOT_AREA"), "message": getattr(exc, "message", str(exc))},
        ) from exc

    night = is_nighttime(payload.departure_time)
    explanations = _compute_cross_mode_explanations(
        request, payload.origin, payload.destination, payload.detour_cap, night, payload.scenario
    )
    return {
        "is_nighttime_weighting": night,
        "modes": explanations,
        "disclaimer": (
            "Mode profiles use documented unvalidated heuristic defaults — NOT empirically calibrated "
            "crash probabilities or guaranteed safety reductions."
        ),
    }
