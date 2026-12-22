"""Pydantic API contracts matching Core Document 02 §6."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

TravelMode = Literal["drive", "two_wheeler", "walk"]
DataMode = Literal["demo", "observed"]
HazardType = Literal[
    "pothole",
    "poor_lighting",
    "flooding",
    "road_surface",
    "obstruction",
    "other",
]


class Coordinate(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0, description="Latitude in decimal degrees")
    lon: float = Field(..., ge=-180.0, le=180.0, description="Longitude in decimal degrees")


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


class SnapshotInfo(BaseModel):
    id: str
    graph_version: str
    evidence_version: str
    created_at: str
    model_version: str
    data_mode: DataMode
    is_synthetic: bool


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    service: str
    version: str
    graph_ready: bool
    node_count: int
    edge_count: int
    snapshot: SnapshotInfo | None = None
    data_mode: DataMode


class RouteCompareRequest(BaseModel):
    origin: Coordinate
    destination: Coordinate
    mode: TravelMode = "drive"
    detour_cap: float = Field(
        default=0.25,
        ge=0.0,
        le=0.50,
        description="Maximum allowed extra travel time fraction over fastest route (0.0 to 0.50)",
    )
    departure_time: datetime | None = Field(
        default=None,
        description="Optional ISO-8601 departure timestamp; affects lighting sensitivity.",
    )
    scenario: Literal["default", "limited_evidence"] = Field(
        default="default",
        description="Demo-only toggle to inspect degraded/low-confidence state (Screen 04).",
    )

    @field_validator("detour_cap")
    @classmethod
    def round_detour_cap(cls, value: float) -> float:
        return round(float(value), 4)


class FactorBreakdown(BaseModel):
    factor: str
    label: str
    weight: float
    avg_hazard: float | None = Field(
        default=None, description="Time-weighted observed normalized hazard [0,1], or null if missing."
    )
    avg_quality: float = Field(..., ge=0.0, le=1.0)
    exposure_contribution: float = Field(..., ge=0.0)
    missing_fraction: float = Field(..., ge=0.0, le=1.0)
    status: Literal["observed", "partial", "unobserved"]


class GeoJSONLineString(BaseModel):
    type: Literal["LineString"] = "LineString"
    coordinates: list[list[float]] = Field(
        ..., description="Ordered [longitude, latitude] coordinate pairs."
    )


class SegmentSummary(BaseModel):
    edge_id: str
    name: str
    length_m: float
    travel_min: float
    risk: float
    confidence: float
    observed_factors: list[str]
    missing_factors: list[str]
    is_hotspot: bool = False


class QualityComponentsSchema(BaseModel):
    coverage: float = Field(..., ge=0.0, le=1.0)
    freshness: float = Field(..., ge=0.0, le=1.0)
    source_reliability: float = Field(..., ge=0.0, le=1.0)
    agreement: float = Field(..., ge=0.0, le=1.0)


class RouteEvidenceSummarySchema(BaseModel):
    base_safety_score: float = Field(..., ge=0.0, le=100.0)
    evidence_confidence_score: float = Field(..., ge=0.0, le=100.0)
    uncertainty_adjusted_score: float = Field(..., ge=0.0, le=100.0)
    evidence_status: Literal["sufficient", "limited", "insufficient_evidence"]
    components: QualityComponentsSchema
    unknown_distance_share: float = Field(..., ge=0.0, le=1.0)
    has_synthetic_data: bool
    conflict_count: int = Field(..., ge=0)
    missing_factors: list[str]
    stale_factors: list[str]
    conflicting_factors: list[str]
    source_ids: list[str]
    structured_explanations: list[dict[str, Any]]
    disclaimer: str


class RouteResult(BaseModel):
    route_id: str
    kind: Literal["fastest", "lower_estimated_risk"]
    label: str
    geometry: GeoJSONLineString
    travel_min: float
    distance_km: float
    exposure_risk_min: float
    score: float = Field(..., ge=0.0, le=100.0)
    confidence: float = Field(..., ge=0.0, le=100.0)
    risk_estimate_uncertain: bool
    eligible_within_cap: bool
    overhead_min: float
    overhead_pct: float
    factor_breakdown: list[FactorBreakdown]
    hotspot: SegmentSummary | None = None
    missing_factors: list[str]
    edge_ids: list[str]
    evidence_summary: RouteEvidenceSummarySchema | None = None


class ReasonItem(BaseModel):
    factor: str
    title: str
    summary: str
    delta_exposure: float
    status: Literal["observed", "partial", "unobserved"]
    direction: Literal["lower_modeled_exposure", "higher_modeled_exposure", "uncertain"]


class ComparisonSummary(BaseModel):
    detour_cap: float
    max_allowed_min: float
    lower_risk_recommended: bool
    badge_suppressed: bool
    suppression_reason: str | None = None
    time_delta_min: float
    exposure_delta_risk_min: float
    exposure_delta_pct: float
    confidence_gap: float
    coverage_comparable: bool
    candidates_evaluated: int
    candidates_eligible: int


class RouteCompareResponse(BaseModel):
    disclaimer: str
    data_mode: DataMode
    is_synthetic: bool
    is_nighttime_weighting: bool
    snapshot: SnapshotInfo
    pilot_area: str
    snapped_origin: Coordinate
    snapped_destination: Coordinate
    routes: list[RouteResult]
    comparison: ComparisonSummary
    reasons: list[ReasonItem]
    hotspot: SegmentSummary | None = None
    warnings: list[str]
    evidence_summary: RouteEvidenceSummarySchema | None = None


class SourceMetadata(BaseModel):
    id: str
    provider: str
    license: str
    resolution: str
    retrieved_at: str
    reliability: float
    provenance_url: str
    is_synthetic: bool


class FactorCoverage(BaseModel):
    factor: str
    label: str
    weight: float
    observed_edges: int
    total_edges: int
    coverage_pct: float
    avg_quality: float
    expired_records: int
    note: str


class DataStatusResponse(BaseModel):
    data_mode: DataMode
    is_synthetic: bool
    pilot_area: str
    snapshot: SnapshotInfo
    total_edges: int
    closed_edges: int
    overall_avg_confidence: float
    factors: list[FactorCoverage]
    sources: list[SourceMetadata]
    limitations: list[str]


class FacilityItem(BaseModel):
    id: str
    name: str
    category: Literal["hospital", "police"]
    location: Coordinate
    address_hint: str
    source_id: str
    observed_at: str
    availability_status: Literal["unverified"] = "unverified"
    note: str


class FacilitiesResponse(BaseModel):
    data_mode: DataMode
    is_synthetic: bool
    warning: str
    emergency_notice: str
    facilities: list[FacilityItem]


class HazardReportRequest(BaseModel):
    type: HazardType
    edge_id: str | None = Field(default=None, max_length=128)
    location: Coordinate | None = None
    note: str | None = Field(default=None, max_length=320)
    cf_turnstile_token: str | None = Field(default=None, max_length=2048)


class HazardReportResponse(BaseModel):
    id: str
    type: HazardType
    edge_id: str | None = None
    location: Coordinate | None = None
    note: str | None = None
    created_at: str
    expires_at: str
    status: Literal["pending_review"] = "pending_review"
    duplicate_of: str | None = None
    message: str


class LandmarkItem(BaseModel):
    id: str
    name: str
    short_label: str
    location: Coordinate
    description: str


class WeatherStatusResponse(BaseModel):
    status: Literal["live", "stale", "unavailable"]
    hazard_value: float | None = None
    quality: float = Field(..., ge=0.0, le=1.0)
    condition: str
    temperature_c: float | None = None
    precipitation_mm: float | None = None
    wind_speed_kmh: float | None = None
    visibility_m: float | None = None
    weather_code: int | None = None
    observed_at: str | None = None
    expires_at: str | None = None
    source_id: str = "src-open-meteo"
    is_synthetic: bool = False
    note: str = ""


class GeocodeResultItem(BaseModel):
    id: str
    name: str
    subtitle: str
    lat: float
    lon: float
    source: Literal["landmark", "photon", "nominatim"]


class GeocodeResponse(BaseModel):
    query: str
    results: list[GeocodeResultItem]


ReportStatus = Literal["pending_review", "approved", "rejected", "duplicate", "expired"]
ModerationAction = Literal["approve", "reject", "mark_duplicate"]


class AdminReportItem(BaseModel):
    id: str
    type: HazardType
    edge_id: str | None = None
    location: Coordinate | None = None
    note: str | None = None
    created_at: str
    expires_at: str
    status: ReportStatus
    duplicate_of: str | None = None
    reviewer_note: str | None = None
    reviewed_at: str | None = None


class ModerationReviewRequest(BaseModel):
    action: ModerationAction
    reviewer_note: str | None = Field(default=None, max_length=320)
    expires_days: int | None = Field(default=None, ge=1, le=90)


class PublishSnapshotResponse(BaseModel):
    snapshot_id: str
    evidence_version: str
    output_path: str
    verified_reports_merged: int
    edges_updated: int
    published_at: str
    message: str


# ---- Authenticated User Profile, Emergency Contacts & Saved Locations ----
UserRole = Literal["user", "moderator", "admin"]


class UserProfileResponse(BaseModel):
    id: str
    display_name: str | None = None
    role: UserRole
    email: str | None = None
    email_verified: bool = False
    preferred_mode: TravelMode = "drive"
    preferred_lang: Literal["en", "mr", "hi"] = "en"
    created_at: str
    updated_at: str


class UpdateProfileRequest(BaseModel):
    # Strict schema rejects client-supplied fields like `role` with 422!
    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, max_length=80)
    preferred_mode: TravelMode | None = None
    preferred_lang: Literal["en", "mr", "hi"] | None = None


class EmergencyContactRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=80)
    phone: str = Field(..., min_length=6, max_length=24)
    relationship: str | None = Field(default=None, max_length=40)


class EmergencyContactResponse(BaseModel):
    id: str
    name: str
    phone: str
    relationship: str | None = None
    created_at: str


class SavedLocationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(..., min_length=1, max_length=80)
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)


class SavedLocationResponse(BaseModel):
    id: str
    label: str
    lat: float
    lon: float
    created_at: str
