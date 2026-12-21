"""POST /api/v1/reports & GET /api/v1/reports [P1] — moderated hazard reports.

Hardening additions:
  - Realistic hazard-specific TTLs (flooding: 12h, obstruction: 24h, potholes/lighting: 30d)
  - Optional Cloudflare Turnstile verification when TURNSTILE_SECRET_KEY is configured
  - Duplicate detection flags corroborating reports for moderators
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.auth import AuthenticatedActor, get_optional_user
from app.config import settings
from app.schemas.contracts import Coordinate, HazardReportRequest, HazardReportResponse

logger = logging.getLogger("saferoute.reports")
router = APIRouter(tags=["reports"])

TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"

# Realistic default expiry window (hours) per hazard type so temporary floods expire fast.
HAZARD_DEFAULT_TTL_HOURS: dict[str, int] = {
    "flooding": 12,
    "obstruction": 24,
    "pothole": 24 * 30,
    "road_surface": 24 * 30,
    "poor_lighting": 24 * 30,
    "other": 24 * 14,
}


def _verify_turnstile_if_enabled(token: str | None, remote_ip: str) -> None:
    secret = settings.turnstile_secret_key.strip()
    if not secret:
        return
    if not token:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "BOT_CHECK_REQUIRED",
                "message": "Complete the anti-bot verification before submitting a hazard report.",
            },
        )
    try:
        with httpx.Client(timeout=4.0) as client:
            resp = client.post(
                TURNSTILE_VERIFY_URL,
                data={"secret": secret, "response": token, "remoteip": remote_ip},
            )
            resp.raise_for_status()
            ok = bool(resp.json().get("success", False))
    except Exception as exc:
        logger.warning("Turnstile verification request failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "BOT_CHECK_UNAVAILABLE",
                "message": "Could not verify anti-bot check. Please retry shortly.",
            },
        ) from exc
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "BOT_CHECK_FAILED",
                "message": "Anti-bot verification failed. Please refresh and try again.",
            },
        )


@router.post("/reports", response_model=HazardReportResponse, status_code=status.HTTP_202_ACCEPTED)
def post_hazard_report(
    payload: HazardReportRequest,
    request: Request,
    actor: AuthenticatedActor | None = Depends(get_optional_user),
) -> HazardReportResponse:
    limiter = request.app.state.report_limiter
    client_ip = request.client.host if request.client else "unknown"
    if not limiter.allow(client_ip):
        raise HTTPException(
            status_code=429,
            detail={
                "code": "RATE_LIMITED",
                "message": "Too many hazard reports submitted. Please wait before submitting again.",
            },
        )

    _verify_turnstile_if_enabled(payload.cf_turnstile_token, client_ip)

    if not payload.edge_id and payload.location is None:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "MISSING_LOCATION",
                "message": "Provide either a road segment edge_id or a map coordinate.",
            },
        )

    db = request.app.state.db
    lat = payload.location.lat if payload.location else None
    lon = payload.location.lon if payload.location else None

    duplicate_of = db.find_recent_duplicate_report(
        hazard_type=payload.type,
        edge_id=payload.edge_id,
        lat=lat,
        lon=lon,
    )

    ttl_hours = HAZARD_DEFAULT_TTL_HOURS.get(payload.type, 24 * 14)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=ttl_hours)
    report_id = f"rpt-{uuid.uuid4().hex[:10]}"
    clean_note = payload.note.strip() if payload.note else None

    record = {
        "id": report_id,
        "type": payload.type,
        "edge_id": payload.edge_id,
        "lat": lat,
        "lon": lon,
        "note": clean_note,
        "created_at": now.isoformat(),
        "expires_at": expires.isoformat(),
        "status": "pending_review",
        "duplicate_of": duplicate_of,
        "submitted_by": actor.user_id if actor is not None else None,
    }
    db.insert_report(record)

    ttl_label = f"{ttl_hours} h" if ttl_hours < 48 else f"{ttl_hours // 24} days"
    msg = (
        f"Corroborating report queued (possible duplicate of {duplicate_of}; auto-expires in {ttl_label}). No instant route change."
        if duplicate_of
        else f"Report received for moderation review (auto-expires in {ttl_label}). Routing risk does not change automatically."
    )
    return HazardReportResponse(
        id=report_id,
        type=payload.type,
        edge_id=payload.edge_id,
        location=payload.location,
        note=clean_note,
        created_at=record["created_at"],
        expires_at=record["expires_at"],
        status="pending_review",
        duplicate_of=duplicate_of,
        message=msg,
    )


@router.get("/reports", response_model=list[HazardReportResponse])
def get_pending_reports(request: Request) -> list[HazardReportResponse]:
    """Public pending summary — redacts free-text notes to avoid accidental PII exposure.

    Full notes are visible only to authenticated moderators/admins via /api/v1/admin/reports.
    """
    db = request.app.state.db
    rows = db.list_pending_reports(limit=25)
    out: list[HazardReportResponse] = []
    for row in rows:
        loc = None
        if row.get("lat") is not None and row.get("lon") is not None:
            loc = Coordinate(lat=float(row["lat"]), lon=float(row["lon"]))
        out.append(
            HazardReportResponse(
                id=row["id"],
                type=row["type"],
                edge_id=row.get("edge_id"),
                location=loc,
                note=None,  # P0 privacy fix: redact public free-text notes
                created_at=row["created_at"],
                expires_at=row["expires_at"],
                status="pending_review",
                duplicate_of=row.get("duplicate_of"),
                message="Pending moderation review; no instant reroute.",
            )
        )
    return out
