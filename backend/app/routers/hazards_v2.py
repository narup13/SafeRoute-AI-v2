"""SafeRoute AI v2.0 Phase 4 — Hazard Trust & Verification API (/api/v2/hazards/*).

Security guarantees:
  - Reporting & confirmations require valid Supabase JWT (`require_authenticated_user`).
  - Moderation transitions & audit queue require `moderator` or `admin` (`require_moderator_or_admin`).
  - Strict `extra='forbid'` rejects any client-supplied `trust_score`, `status`, or `verified` field.
  - Public GET redacts notes and reporter identifiers.
  - Does NOT claim integration with municipal authorities.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

from app.auth import AuthenticatedActor, require_authenticated_user, require_moderator_or_admin
from app.config import settings
from app.schemas.contracts import Coordinate, HazardType
from app.services.hazard_trust import (
    ConfirmationVote,
    HazardLifecycleStatus,
    HazardStoreError,
    SQLiteHazardTrustStore,
)
from app.services.turnstile import verify_turnstile_token

router = APIRouter(prefix="/v2/hazards", tags=["hazards-v2"])


class CreateHazardV2Request(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: HazardType
    edge_id: str | None = Field(default=None, max_length=128)
    location: Coordinate | None = None
    note: str | None = Field(default=None, max_length=320)
    source_type: Literal["authenticated_user", "campus_audit"] = "authenticated_user"
    ttl_hours: int | None = Field(default=None, ge=1, le=2160)
    cf_turnstile_token: str | None = Field(default=None, max_length=2048)


class ConfirmHazardRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vote: ConfirmationVote
    note: str | None = Field(default=None, max_length=240)


class TransitionHazardRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_status: HazardLifecycleStatus
    reviewer_note: str | None = Field(default=None, max_length=320)
    expires_hours: int | None = Field(default=None, ge=1, le=2160)


def _get_store(request: Request) -> SQLiteHazardTrustStore:
    store = getattr(request.app.state, "hazard_store", None)
    if store is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "HAZARD_STORE_NOT_READY", "message": "Hazard trust store not initialized."},
        )
    return store


@router.post("", status_code=status.HTTP_201_CREATED)
def post_create_hazard(
    payload: CreateHazardV2Request,
    request: Request,
    actor: AuthenticatedActor = Depends(require_authenticated_user),
) -> dict[str, Any]:
    limiter = request.app.state.report_limiter
    client_ip = request.client.host if request.client else "unknown"
    if not limiter.allow(client_ip):
        raise HTTPException(
            status_code=429,
            detail={"code": "RATE_LIMITED", "message": "Too many hazard reports submitted. Please wait."},
        )

    verify_turnstile_token(
        payload.cf_turnstile_token,
        client_ip,
        secret_key=settings.turnstile_secret_key,
        environment=getattr(settings, "environment", "development"),
    )

    store = _get_store(request)
    try:
        item = store.create_hazard(
            hazard_type=payload.type,
            submitted_by=actor.user_id,
            edge_id=payload.edge_id,
            lat=payload.location.lat if payload.location else None,
            lon=payload.location.lon if payload.location else None,
            note=payload.note,
            source_type=payload.source_type,
            ttl_hours=payload.ttl_hours,
        )
    except HazardStoreError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

    # Public creation response avoids echoing internal reviewer fields
    item.pop("reviewer_id", None)
    item["notice"] = (
        "Provisional warning active (UNVERIFIED — not confirmed by moderators or municipal authorities)."
        if item["provisional_warning"]
        else "Submitted as pending. Requires independent corroboration or moderator verification."
    )
    return item


@router.get("")
def get_public_hazards(
    request: Request,
    hazard_status: str = Query(default="all", alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    """Public sanitized hazard list (free-text notes and reporter user IDs redacted)."""
    store = _get_store(request)
    items = store.list_hazards(status=hazard_status, include_private=False, limit=limit)
    return {
        "hazards": items,
        "disclaimer": (
            "Community-submitted hazard lifecycle only — NOT integrated with or confirmed by municipal authorities."
        ),
    }


@router.post("/{hazard_id}/confirm")
def post_confirm_or_dispute_hazard(
    hazard_id: str,
    payload: ConfirmHazardRequest,
    request: Request,
    actor: AuthenticatedActor = Depends(require_authenticated_user),
) -> dict[str, Any]:
    store = _get_store(request)
    try:
        updated = store.confirm_or_dispute(
            hazard_id=hazard_id,
            user_id=actor.user_id,
            vote=payload.vote,
            note=payload.note,
        )
    except HazardStoreError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    return updated


@router.get("/admin/queue")
def get_admin_hazard_queue(
    request: Request,
    hazard_status: str = Query(default="all", alias="status"),
    limit: int = Query(default=100, ge=1, le=300),
    _actor: AuthenticatedActor = Depends(require_moderator_or_admin),
) -> dict[str, Any]:
    store = _get_store(request)
    items = store.list_hazards(status=hazard_status, include_private=True, limit=limit)
    return {"hazards": items}


@router.get("/admin/{hazard_id}/audit")
def get_hazard_audit(
    hazard_id: str,
    request: Request,
    _actor: AuthenticatedActor = Depends(require_moderator_or_admin),
) -> dict[str, Any]:
    store = _get_store(request)
    return {"hazard_id": hazard_id, "events": store.get_audit_log(hazard_id)}


@router.post("/{hazard_id}/transition")
def post_transition_hazard(
    hazard_id: str,
    payload: TransitionHazardRequest,
    request: Request,
    actor: AuthenticatedActor = Depends(require_moderator_or_admin),
) -> dict[str, Any]:
    store = _get_store(request)
    try:
        updated = store.transition_status(
            hazard_id=hazard_id,
            target_status=payload.target_status,
            reviewer_id=actor.user_id,
            reviewer_note=payload.reviewer_note,
            expires_hours=payload.expires_hours,
        )
    except HazardStoreError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    return updated
