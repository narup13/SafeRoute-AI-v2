"""POST /api/v1/routes/compare and GET /api/v1/landmarks endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.config import settings
from app.schemas.contracts import (
    Coordinate,
    LandmarkItem,
    RouteCompareRequest,
    RouteCompareResponse,
)
from app.services.compare_service import CompareError, compare_routes

router = APIRouter(tags=["routes"])


@router.post("/routes/compare", response_model=RouteCompareResponse)
def post_compare_routes(payload: RouteCompareRequest, request: Request) -> RouteCompareResponse:
    limiter = request.app.state.compare_limiter
    client_ip = request.client.host if request.client else "unknown"
    if not limiter.allow(client_ip):
        raise HTTPException(
            status_code=429,
            detail={
                "code": "RATE_LIMITED",
                "message": "Too many route comparison requests. Please wait a moment and try again.",
            },
        )

    snapshot = getattr(request.app.state, "snapshot", None)
    if payload.mode == "walk":
        walk_snap = getattr(request.app.state, "walk_snapshot", None)
        if walk_snap is not None:
            snapshot = walk_snap
    if snapshot is None:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "GRAPH_UNAVAILABLE",
                "message": "Routing graph snapshot is currently unavailable. Please retry.",
            },
        )

    try:
        # Privacy control: do not log raw origin/destination coordinates.
        weather_svc = getattr(request.app.state, "weather_service", None)
        weather_snap = weather_svc.get_current() if weather_svc is not None else None
        return compare_routes(payload, snapshot, settings, weather_snapshot=weather_snap)
    except CompareError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={
                "code": exc.code,
                "message": exc.message,
                "details": exc.details,
            },
        ) from exc


@router.get("/landmarks", response_model=list[LandmarkItem])
def get_landmarks(request: Request) -> list[LandmarkItem]:
    snapshot = getattr(request.app.state, "snapshot", None)
    if snapshot is None:
        raise HTTPException(
            status_code=503,
            detail={"code": "GRAPH_UNAVAILABLE", "message": "Routing graph snapshot is unavailable."},
        )
    return [
        LandmarkItem(
            id=str(item["id"]),
            name=str(item["name"]),
            short_label=str(item.get("short_label", item["name"])),
            location=Coordinate(lat=float(item["lat"]), lon=float(item["lon"])),
            description=str(item.get("description", "")),
        )
        for item in snapshot.landmarks
    ]
