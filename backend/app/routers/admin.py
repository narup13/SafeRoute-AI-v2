"""Authenticated moderator review queue & versioned snapshot publisher (/api/v1/admin/*).

Fail-closed security:
  - If MODERATOR_API_KEY env var is unset, all /admin/* endpoints return 503.
  - Token is verified using secrets.compare_digest (constant-time).
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status

from app.config import settings
from app.data.loader import load_snapshot
from app.routing.engine import invalidate_prepared_cache
from app.schemas.contracts import (
    AdminReportItem,
    Coordinate,
    ModerationReviewRequest,
    PublishSnapshotResponse,
)
from app.services.snapshot_publisher import publish_verified_snapshot

router = APIRouter(prefix="/admin", tags=["moderator"])

ACTION_TO_STATUS = {
    "approve": "approved",
    "reject": "rejected",
    "mark_duplicate": "duplicate",
}


def require_moderator(authorization: str | None = Header(default=None)) -> None:
    configured = settings.moderator_api_key.strip()
    if not configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "MODERATOR_AUTH_NOT_CONFIGURED",
                "message": "Set MODERATOR_API_KEY on the server to enable moderator endpoints.",
            },
        )
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "UNAUTHORIZED",
                "message": "Missing Bearer moderator token.",
            },
        )
    token = authorization[7:].strip()
    if not secrets.compare_digest(token, configured):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "FORBIDDEN",
                "message": "Invalid moderator token.",
            },
        )


def _to_admin_item(row: dict) -> AdminReportItem:
    loc = None
    if row.get("lat") is not None and row.get("lon") is not None:
        loc = Coordinate(lat=float(row["lat"]), lon=float(row["lon"]))
    return AdminReportItem(
        id=str(row["id"]),
        type=row["type"],
        edge_id=row.get("edge_id"),
        location=loc,
        note=row.get("note"),
        created_at=str(row["created_at"]),
        expires_at=str(row["expires_at"]),
        status=row["status"],
        duplicate_of=row.get("duplicate_of"),
        reviewer_note=row.get("reviewer_note"),
        reviewed_at=row.get("reviewed_at"),
    )


@router.get("/reports", response_model=list[AdminReportItem], dependencies=[Depends(require_moderator)])
def admin_list_reports(
    request: Request,
    report_status: str = Query(default="pending_review", alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[AdminReportItem]:
    rows = request.app.state.db.list_reports(status=report_status, limit=limit)
    return [_to_admin_item(row) for row in rows]


@router.post(
    "/reports/{report_id}/review",
    response_model=AdminReportItem,
    dependencies=[Depends(require_moderator)],
)
def admin_review_report(
    report_id: str,
    payload: ModerationReviewRequest,
    request: Request,
) -> AdminReportItem:
    new_status = ACTION_TO_STATUS[payload.action]
    expires_at = None
    if payload.expires_days is not None:
        expires_at = (datetime.now(timezone.utc) + timedelta(days=payload.expires_days)).isoformat()

    updated = request.app.state.db.review_report(
        report_id=report_id,
        action=payload.action,
        new_status=new_status,
        reviewer_note=payload.reviewer_note.strip() if payload.reviewer_note else None,
        expires_at=expires_at,
    )
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "REPORT_NOT_FOUND", "message": f"Report '{report_id}' not found."},
        )
    return _to_admin_item(updated)


@router.post(
    "/snapshots/publish",
    response_model=PublishSnapshotResponse,
    dependencies=[Depends(require_moderator)],
)
def admin_publish_snapshot(request: Request) -> PublishSnapshotResponse:
    db = request.app.state.db
    approved = db.list_approved_active_reports()
    base_path = getattr(request.app.state, "snapshot_path", None) or settings.snapshot_path
    result = publish_verified_snapshot(
        base_snapshot_path=base_path,
        output_dir=settings.published_snapshots_dir,
        approved_reports=approved,
    )
    # Hot-reload the live in-memory routing snapshot atomically and clear adjacency cache
    result_path = Path(result["output_path"])
    new_snapshot = load_snapshot(
        result_path,
        facilities_override_path=settings.facilities_override_path,
    )
    invalidate_prepared_cache()
    request.app.state.snapshot = new_snapshot
    request.app.state.active_snapshot_path = result_path
    db.sync_snapshot_metadata(
        result["snapshot_meta"],
        result["sources"],
        verified_reports_merged=result["verified_reports_merged"],
    )
    return PublishSnapshotResponse(
        snapshot_id=result["snapshot_id"],
        evidence_version=result["evidence_version"],
        output_path=result["output_path"],
        verified_reports_merged=result["verified_reports_merged"],
        edges_updated=result["edges_updated"],
        published_at=result["published_at"],
        message=(
            f"Published snapshot {result['snapshot_id']} merging "
            f"{result['verified_reports_merged']} approved report(s) across {result['edges_updated']} segment(s)."
        ),
    )
