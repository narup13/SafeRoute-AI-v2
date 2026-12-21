"""GET /api/v1/weather/current and GET /api/v1/geocode endpoints (Phase 1 live feeds)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from app.schemas.contracts import GeocodeResponse, GeocodeResultItem, WeatherStatusResponse

router = APIRouter(tags=["live-feeds"])


@router.get("/weather/current", response_model=WeatherStatusResponse)
def get_weather_current(
    request: Request,
    refresh: bool = Query(default=False, description="Force refresh from Open-Meteo"),
) -> WeatherStatusResponse:
    svc = request.app.state.weather_service
    snap = svc.get_current(force_refresh=refresh)
    return WeatherStatusResponse(
        status=snap.status,  # type: ignore[arg-type]
        hazard_value=snap.hazard_value,
        quality=snap.quality,
        condition=snap.condition,
        temperature_c=snap.temperature_c,
        precipitation_mm=snap.precipitation_mm,
        wind_speed_kmh=snap.wind_speed_kmh,
        visibility_m=snap.visibility_m,
        weather_code=snap.weather_code,
        observed_at=snap.observed_at,
        expires_at=snap.expires_at,
        source_id=snap.source_id,
        is_synthetic=snap.is_synthetic,
        note=(
            "Live Open-Meteo city-scale weather (no API key); coarse resolution caps quality at 0.78."
            if snap.status == "live"
            else "Fallback state: live weather unavailable or stale. No clear-weather assumptions made."
        ),
    )


@router.get("/geocode", response_model=GeocodeResponse)
def get_geocode(
    request: Request,
    q: str = Query(..., min_length=2, max_length=100, description="Place or street name"),
    limit: int = Query(default=6, ge=1, le=10),
) -> GeocodeResponse:
    limiter = request.app.state.geocode_limiter
    client_ip = request.client.host if request.client else "unknown"
    if not limiter.allow(client_ip):
        raise HTTPException(
            status_code=429,
            detail={
                "code": "RATE_LIMITED",
                "message": "Too many search requests. Please wait a moment.",
            },
        )

    snapshot = getattr(request.app.state, "snapshot", None)
    landmarks = snapshot.landmarks if snapshot is not None else []
    svc = request.app.state.geocode_service
    hits = svc.search(q, landmarks=landmarks, limit=limit)
    return GeocodeResponse(
        query=q.strip(),
        results=[
            GeocodeResultItem(
                id=h.id,
                name=h.name,
                subtitle=h.subtitle,
                lat=h.lat,
                lon=h.lon,
                source=h.source,  # type: ignore[arg-type]
            )
            for h in hits
        ],
    )
