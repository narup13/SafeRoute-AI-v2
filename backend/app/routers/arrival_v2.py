"""SafeRoute AI v2.0 Phase 5 — Arrival-Time Risk Assessment API (/api/v2/arrival/*)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field

from app.config import settings
from app.routing.engine import snap_to_nearest_node
from app.schemas.contracts import Coordinate, TravelMode
from app.services.arrival_risk import (
    WeatherHeuristicConfig,
    compare_departure_times,
    plan_time_dependent_route,
)
from app.services.compare_service import _check_pilot_bounds

router = APIRouter(prefix="/v2/arrival", tags=["arrival-risk-v2"])


class ArrivalAssessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    origin: Coordinate
    destination: Coordinate
    mode: TravelMode = "drive"
    departure_time: datetime | None = None


class CompareDeparturesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    origin: Coordinate
    destination: Coordinate
    mode: TravelMode = "drive"
    departure_times: list[datetime] | None = Field(default=None, max_length=6)
    offset_hours: list[int] | None = Field(default=None, max_length=6)


def _resolve_graph_and_nodes(request: Request, origin: Coordinate, dest: Coordinate, mode: str):
    walk_snap = getattr(request.app.state, "walk_snapshot", None)
    snapshot = walk_snap if (mode == "walk" and walk_snap is not None) else request.app.state.snapshot
    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "GRAPH_NOT_READY", "message": "Road graph snapshot is not loaded."},
        )
    try:
        _check_pilot_bounds(origin, "Origin", settings, snapshot)
        _check_pilot_bounds(dest, "Destination", settings, snapshot)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": getattr(exc, "code", "OUT_OF_PILOT_AREA"), "message": getattr(exc, "message", str(exc))},
        ) from exc

    so = snap_to_nearest_node(snapshot.graph, origin.lat, origin.lon, settings.max_snap_distance_m)
    sd = snap_to_nearest_node(snapshot.graph, dest.lat, dest.lon, settings.max_snap_distance_m)
    if so is None or sd is None or so[0] == sd[0]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_TRIP_PINS", "message": "Select two distinct points near modeled roads."},
        )
    return snapshot, so[0], sd[0]


@router.post("/assess")
def post_assess_arrival_risk(request: Request, payload: ArrivalAssessRequest) -> dict[str, Any]:
    snapshot, origin_node, dest_node = _resolve_graph_and_nodes(
        request, payload.origin, payload.destination, payload.mode
    )
    forecast_service = request.app.state.forecast_service
    dep = payload.departure_time or datetime.now(timezone.utc)
    result = plan_time_dependent_route(
        snapshot.graph,
        origin_node,
        dest_node,
        dep,
        forecast_service,
        mode=payload.mode,
        config=WeatherHeuristicConfig(),
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NO_ROUTE_FOUND", "message": "No accessible route found."},
        )
    return {
        **result,
        "disclaimer": (
            "Hourly Open-Meteo weather heuristic only (non-ML). Rainfall proxies do NOT confirm "
            "actual road flooding or predict accident probabilities."
        ),
    }


@router.post("/compare-departures")
def post_compare_departures(request: Request, payload: CompareDeparturesRequest) -> dict[str, Any]:
    snapshot, origin_node, dest_node = _resolve_graph_and_nodes(
        request, payload.origin, payload.destination, payload.mode
    )
    forecast_service = request.app.state.forecast_service
    now_utc = datetime.now(timezone.utc)

    if payload.departure_times:
        times = payload.departure_times
    else:
        offsets = payload.offset_hours if payload.offset_hours else [0, 2, 6, 12]
        times = [now_utc + timedelta(hours=max(0, min(42, int(h)))) for h in offsets]

    results = compare_departure_times(
        snapshot.graph,
        origin_node,
        dest_node,
        times,
        forecast_service,
        mode=payload.mode,
        config=WeatherHeuristicConfig(),
        reference_time=now_utc,
    )
    return {
        "mode": payload.mode,
        "model_type": "deterministic_heuristic",
        "is_ml_model": False,
        "flood_inferred": False,
        "comparisons": results,
        "disclaimer": (
            "Hourly Open-Meteo forecast heuristic only (non-ML). Rainfall proxies do NOT confirm "
            "actual road flooding or predict accident probabilities."
        ),
    }
