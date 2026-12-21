"""GET /api/v1/facilities endpoint [P1] — mapped emergency support locations."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from app.schemas.contracts import Coordinate, FacilitiesResponse, FacilityItem

router = APIRouter(tags=["facilities"])


@router.get("/facilities", response_model=FacilitiesResponse)
def get_facilities(
    request: Request,
    min_lat: float | None = Query(default=None, ge=-90.0, le=90.0),
    max_lat: float | None = Query(default=None, ge=-90.0, le=90.0),
    min_lon: float | None = Query(default=None, ge=-180.0, le=180.0),
    max_lon: float | None = Query(default=None, ge=-180.0, le=180.0),
) -> FacilitiesResponse:
    snapshot = getattr(request.app.state, "snapshot", None)
    if snapshot is None:
        raise HTTPException(
            status_code=503,
            detail={"code": "GRAPH_UNAVAILABLE", "message": "Facility data is unavailable."},
        )

    out: list[FacilityItem] = []
    for item in snapshot.facilities:
        lat = float(item["lat"])
        lon = float(item["lon"])
        if min_lat is not None and lat < min_lat:
            continue
        if max_lat is not None and lat > max_lat:
            continue
        if min_lon is not None and lon < min_lon:
            continue
        if max_lon is not None and lon > max_lon:
            continue
        out.append(
            FacilityItem(
                id=str(item["id"]),
                name=str(item["name"]),
                category=item["category"],
                location=Coordinate(lat=lat, lon=lon),
                address_hint=str(item.get("address_hint", "")),
                source_id=str(item.get("source_id", "demo-facilities-v1")),
                observed_at=str(item.get("observed_at", "")),
                availability_status="unverified",
                note=str(item.get("note", "Mapped location only; status unknown.")),
            )
        )

    is_syn = bool(snapshot.snapshot_meta.get("is_synthetic", True))
    return FacilitiesResponse(
        data_mode="demo" if is_syn else "observed",
        is_synthetic=is_syn,
        warning="Availability not verified. Do not assume facilities are open, staffed, or reachable.",
        emergency_notice="In an emergency, call local emergency services (112).",
        facilities=out,
    )
