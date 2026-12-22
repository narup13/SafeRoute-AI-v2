"""SafeRoute AI v2.0 Phase 6 — Emergency Accessibility API (/api/v2/emergency/*)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field

from app.config import settings
from app.routing.engine import snap_to_nearest_node
from app.schemas.contracts import TravelMode

router = APIRouter(prefix="/v2/emergency", tags=["emergency-v2"])


class EmergencyAssessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    edge_ids: list[str] = Field(default_factory=list, max_length=2000)
    coordinates: list[list[float]] = Field(
        default_factory=list,
        max_length=500,
        description="Optional GeoJSON [lon, lat] route points if edge_ids are omitted.",
    )
    mode: TravelMode = "drive"


@router.post("/assess")
def post_assess_emergency_accessibility(
    request: Request,
    payload: EmergencyAssessRequest,
) -> dict[str, Any]:
    walk_snap = getattr(request.app.state, "walk_snapshot", None)
    main_snap = getattr(request.app.state, "snapshot", None)
    snapshot = walk_snap if (payload.mode == "walk" and walk_snap is not None) else main_snap
    if snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "GRAPH_NOT_READY", "message": "Road graph snapshot is unavailable."},
        )

    if not payload.edge_ids and not payload.coordinates:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "MISSING_ROUTE", "message": "Provide edge_ids or route coordinates."},
        )

    route_nodes: list[str] = []
    seen: set[str] = set()
    for eid in payload.edge_ids:
        meta = snapshot.edge_lookup.get(eid)
        if not meta:
            continue
        for nid in (str(meta["u"]), str(meta["v"])):
            if nid not in seen:
                seen.add(nid)
                route_nodes.append(nid)

    if not route_nodes and payload.coordinates:
        step = max(1, len(payload.coordinates) // 25)
        for pt in payload.coordinates[::step]:
            if len(pt) >= 2:
                snapped = snap_to_nearest_node(
                    snapshot.graph, float(pt[1]), float(pt[0]), settings.max_snap_distance_m
                )
                if snapped and snapped[0] not in seen:
                    seen.add(snapped[0])
                    route_nodes.append(snapped[0])

    # Facilities live on main snapshot (or walk snapshot if populated)
    facilities = snapshot.facilities or (main_snap.facilities if main_snap is not None else [])
    svc = request.app.state.emergency_service
    return svc.assess(
        snapshot_id=str(snapshot.snapshot_meta.get("id", "unknown")),
        graph=snapshot.graph,
        facilities=facilities,
        route_nodes=route_nodes,
        mode=payload.mode,
        max_snap_distance_m=settings.max_snap_distance_m,
        is_synthetic_snapshot=bool(snapshot.snapshot_meta.get("is_synthetic", True)),
    )
