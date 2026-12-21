"""GET /api/v1/data/status endpoint — provenance, coverage, age and limitations."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.config import settings
from app.risk.carre import FACTOR_LABELS, get_factor_weights, is_evidence_expired
from app.schemas.contracts import (
    DataStatusResponse,
    FactorCoverage,
    SnapshotInfo,
    SourceMetadata,
)

router = APIRouter(tags=["data"])


@router.get("/data/status", response_model=DataStatusResponse)
def get_data_status(request: Request) -> DataStatusResponse:
    snapshot = getattr(request.app.state, "snapshot", None)
    if snapshot is None:
        raise HTTPException(
            status_code=503,
            detail={"code": "GRAPH_UNAVAILABLE", "message": "Snapshot metadata is unavailable."},
        )

    total_edges = len(snapshot.edge_lookup)
    closed_edges = sum(1 for e in snapshot.edge_lookup.values() if e.get("is_closed", False))

    is_syn = bool(snapshot.snapshot_meta.get("is_synthetic", True))
    weather_svc = getattr(request.app.state, "weather_service", None)
    weather_live = weather_svc is not None and weather_svc.enabled

    factor_notes = {
        "accident_history": (
            "Synthetic demo records; replace with lawful geocoded MoRTH/local data before public pilot."
            if is_syn
            else "No lawful geocoded incident records loaded yet; missing segments use prior p=0.5 (q=0)."
        ),
        "road_surface": (
            "Synthetic demo surface ratings; replace with audited pothole/surface observations."
            if is_syn
            else "Derived from observed OSM surface & smoothness tags; missing tags remain unobserved (q=0)."
        ),
        "lighting": (
            "Synthetic demo night-lighting flags; mode and departure-time dependent."
            if is_syn
            else "Derived from observed OSM lit=* tags; missing tags remain unobserved (q=0)."
        ),
        "weather": (
            "Live Open-Meteo weather overlaid at request time (90-min TTL, coarse city-scale quality 0.78)."
            if weather_live
            else "Snapshot baseline weather score (live weather disabled)."
        ),
    }

    factors: list[FactorCoverage] = []
    weighted_conf_sum = 0.0
    for factor, weight in get_factor_weights("drive").items():
        observed = 0
        qual_sum = 0.0
        expired = 0
        for edge_id in snapshot.edge_lookup:
            ev = snapshot.evidence_by_edge.get(edge_id, {}).get(factor)
            if ev is None:
                continue
            if is_evidence_expired(ev):
                expired += 1
                continue
            if ev.value is not None and ev.quality > 0:
                observed += 1
                qual_sum += ev.quality
        avg_q = (qual_sum / total_edges) if total_edges > 0 else 0.0
        weighted_conf_sum += weight * avg_q
        factors.append(
            FactorCoverage(
                factor=factor,
                label=FACTOR_LABELS[factor],
                weight=weight,
                observed_edges=observed,
                total_edges=total_edges,
                coverage_pct=round((observed / total_edges * 100.0) if total_edges else 0.0, 1),
                avg_quality=round(avg_q, 3),
                expired_records=expired,
                note=factor_notes.get(factor, ""),
            )
        )

    meta = snapshot.snapshot_meta
    snap_info = SnapshotInfo(
        id=str(meta["id"]),
        graph_version=str(meta["graph_version"]),
        evidence_version=str(meta["evidence_version"]),
        created_at=str(meta["created_at"]),
        model_version=str(meta.get("model_version", settings.model_version)),
        data_mode="demo" if meta.get("is_synthetic", True) else "observed",
        is_synthetic=bool(meta.get("is_synthetic", True)),
    )

    return DataStatusResponse(
        data_mode=snap_info.data_mode,
        is_synthetic=snap_info.is_synthetic,
        pilot_area=snapshot.pilot_area,
        snapshot=snap_info,
        total_edges=total_edges,
        closed_edges=closed_edges,
        overall_avg_confidence=round(weighted_conf_sum * 100.0, 1),
        factors=factors,
        sources=[SourceMetadata(**src) for src in snapshot.sources],
        limitations=[
            *snapshot.limitations,
            "Note: overall_avg_confidence reflects stored snapshot evidence only; live Open-Meteo weather is overlaid dynamically during route comparisons.",
        ],
    )
