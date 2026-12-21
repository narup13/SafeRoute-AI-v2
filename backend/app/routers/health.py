"""GET /api/v1/health endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.config import settings
from app.schemas.contracts import HealthResponse, SnapshotInfo

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def get_health(request: Request) -> HealthResponse:
    snapshot = getattr(request.app.state, "snapshot", None)
    if snapshot is None:
        return HealthResponse(
            status="degraded",
            service=settings.app_name,
            version=settings.app_version,
            graph_ready=False,
            node_count=0,
            edge_count=0,
            snapshot=None,
            data_mode="demo",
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
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        graph_ready=True,
        node_count=snapshot.graph.number_of_nodes(),
        edge_count=snapshot.graph.number_of_edges(),
        snapshot=snap_info,
        data_mode=snap_info.data_mode,
    )
