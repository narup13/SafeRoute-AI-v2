"""Authenticated user endpoints (/api/v1/me/*) with strict owner-only isolation.

Never allows clients to modify their own `role` (both schema `extra="forbid"` and DB layer block it).
Emergency contacts and saved locations are strictly scoped to `actor.user_id`.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.auth import AuthenticatedActor, require_authenticated_user
from app.schemas.contracts import (
    AdminReportItem,
    Coordinate,
    EmergencyContactRequest,
    EmergencyContactResponse,
    SavedLocationRequest,
    SavedLocationResponse,
    UpdateProfileRequest,
    UserProfileResponse,
)

router = APIRouter(prefix="/me", tags=["account"])


@router.get("", response_model=UserProfileResponse)
def get_my_profile(
    request: Request,
    actor: AuthenticatedActor = Depends(require_authenticated_user),
) -> UserProfileResponse:
    profile = request.app.state.db.ensure_user_profile(actor.user_id)
    return UserProfileResponse(
        id=str(profile["id"]),
        display_name=profile.get("display_name"),
        role=profile["role"],
        email=actor.email,
        email_verified=actor.email_verified,
        preferred_mode=profile.get("preferred_mode", "drive"),
        preferred_lang=profile.get("preferred_lang", "en"),
        created_at=str(profile["created_at"]),
        updated_at=str(profile["updated_at"]),
    )


@router.patch("", response_model=UserProfileResponse)
def update_my_profile(
    payload: UpdateProfileRequest,
    request: Request,
    actor: AuthenticatedActor = Depends(require_authenticated_user),
) -> UserProfileResponse:
    updated = request.app.state.db.update_user_profile(
        actor.user_id,
        display_name=payload.display_name,
        preferred_mode=payload.preferred_mode,
        preferred_lang=payload.preferred_lang,
    )
    return UserProfileResponse(
        id=str(updated["id"]),
        display_name=updated.get("display_name"),
        role=updated["role"],
        email=actor.email,
        email_verified=actor.email_verified,
        preferred_mode=updated.get("preferred_mode", "drive"),
        preferred_lang=updated.get("preferred_lang", "en"),
        created_at=str(updated["created_at"]),
        updated_at=str(updated["updated_at"]),
    )


@router.get("/reports", response_model=list[AdminReportItem])
def get_my_reports(
    request: Request,
    actor: AuthenticatedActor = Depends(require_authenticated_user),
) -> list[AdminReportItem]:
    rows = request.app.state.db.list_user_reports(actor.user_id, limit=50)
    out: list[AdminReportItem] = []
    for row in rows:
        loc = None
        if row.get("lat") is not None and row.get("lon") is not None:
            loc = Coordinate(lat=float(row["lat"]), lon=float(row["lon"]))
        out.append(
            AdminReportItem(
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
        )
    return out


# ---- Emergency Contacts (strict owner-only) ----
@router.get("/contacts", response_model=list[EmergencyContactResponse])
def list_my_contacts(
    request: Request,
    actor: AuthenticatedActor = Depends(require_authenticated_user),
) -> list[EmergencyContactResponse]:
    rows = request.app.state.db.list_emergency_contacts(actor.user_id)
    return [
        EmergencyContactResponse(
            id=str(r["id"]),
            name=r["name"],
            phone=r["phone"],
            relationship=r.get("relationship"),
            created_at=str(r["created_at"]),
        )
        for r in rows
    ]


@router.post("/contacts", response_model=EmergencyContactResponse, status_code=status.HTTP_201_CREATED)
def create_my_contact(
    payload: EmergencyContactRequest,
    request: Request,
    actor: AuthenticatedActor = Depends(require_authenticated_user),
) -> EmergencyContactResponse:
    row = request.app.state.db.add_emergency_contact(
        actor.user_id,
        name=payload.name,
        phone=payload.phone,
        relationship=payload.relationship,
    )
    return EmergencyContactResponse(
        id=str(row["id"]),
        name=row["name"],
        phone=row["phone"],
        relationship=row.get("relationship"),
        created_at=str(row["created_at"]),
    )


@router.delete("/contacts/{contact_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_my_contact(
    contact_id: str,
    request: Request,
    actor: AuthenticatedActor = Depends(require_authenticated_user),
) -> None:
    deleted = request.app.state.db.delete_emergency_contact(actor.user_id, contact_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "CONTACT_NOT_FOUND", "message": "Emergency contact not found."},
        )


# ---- Saved Locations (strict owner-only) ----
@router.get("/locations", response_model=list[SavedLocationResponse])
def list_my_locations(
    request: Request,
    actor: AuthenticatedActor = Depends(require_authenticated_user),
) -> list[SavedLocationResponse]:
    rows = request.app.state.db.list_saved_locations(actor.user_id)
    return [
        SavedLocationResponse(
            id=str(r["id"]),
            label=r["label"],
            lat=float(r["lat"]),
            lon=float(r["lon"]),
            created_at=str(r["created_at"]),
        )
        for r in rows
    ]


@router.post("/locations", response_model=SavedLocationResponse, status_code=status.HTTP_201_CREATED)
def create_my_location(
    payload: SavedLocationRequest,
    request: Request,
    actor: AuthenticatedActor = Depends(require_authenticated_user),
) -> SavedLocationResponse:
    row = request.app.state.db.add_saved_location(
        actor.user_id,
        label=payload.label,
        lat=payload.lat,
        lon=payload.lon,
    )
    return SavedLocationResponse(
        id=str(row["id"]),
        label=row["label"],
        lat=float(row["lat"]),
        lon=float(row["lon"]),
        created_at=str(row["created_at"]),
    )


@router.delete("/locations/{location_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_my_location(
    location_id: str,
    request: Request,
    actor: AuthenticatedActor = Depends(require_authenticated_user),
) -> None:
    deleted = request.app.state.db.delete_saved_location(actor.user_id, location_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "LOCATION_NOT_FOUND", "message": "Saved location not found."},
        )
