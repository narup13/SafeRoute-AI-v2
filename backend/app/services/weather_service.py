"""Live Open-Meteo weather fetcher with TTL expiry, caching, and graceful fallback.

Uses Open-Meteo (free, no API key required): https://open-meteo.com/
Never fabricates clear weather on outage — returns stale/unavailable metadata so CARRE
degrades confidence or keeps snapshot baseline transparently.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

logger = logging.getLogger("saferoute.weather")

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"

# Normalized hazard mapping for WMO weather interpretation codes
# https://open-meteo.com/en/docs
def wmo_code_hazard(code: int | None) -> tuple[float, str]:
    if code is None:
        return (0.30, "Unknown weather code")
    if code == 0:
        return (0.08, "Clear sky")
    if code in (1, 2):
        return (0.14, "Mainly clear / partly cloudy")
    if code == 3:
        return (0.20, "Overcast")
    if code in (45, 48):
        return (0.58, "Fog / depositing rime fog")
    if code in (51, 53, 55):
        return (0.42, "Drizzle")
    if code in (56, 57):
        return (0.62, "Freezing drizzle")
    if code in (61, 80):
        return (0.52, "Light rain / showers")
    if code in (63, 81):
        return (0.68, "Moderate rain / showers")
    if code in (65, 82):
        return (0.86, "Heavy rain / violent showers")
    if code in (66, 67):
        return (0.82, "Freezing rain")
    if code in (71, 73, 75, 77, 85, 86):
        return (0.78, "Snow / icy conditions")
    if code == 95:
        return (0.90, "Thunderstorm")
    if code in (96, 99):
        return (0.96, "Thunderstorm with hail")
    return (0.35, f"Weather code {code}")


def compute_weather_hazard(
    weather_code: int | None,
    precipitation_mm: float | None = None,
    visibility_m: float | None = None,
    wind_kmh: float | None = None,
) -> tuple[float, str]:
    """Combine WMO code, rain rate, visibility, and wind into normalized [0, 1] hazard."""
    base_hazard, desc = wmo_code_hazard(weather_code)
    hazard = base_hazard

    if precipitation_mm is not None and precipitation_mm > 0:
        if precipitation_mm >= 10.0:
            hazard = max(hazard, 0.88)
        elif precipitation_mm >= 4.0:
            hazard = max(hazard, 0.72)
        elif precipitation_mm >= 1.0:
            hazard = max(hazard, 0.56)
        else:
            hazard = max(hazard, 0.40)

    if visibility_m is not None:
        if visibility_m < 500:
            hazard = max(hazard, 0.85)
        elif visibility_m < 1500:
            hazard = max(hazard, 0.65)
        elif visibility_m < 4000:
            hazard = max(hazard, 0.45)

    if wind_kmh is not None:
        if wind_kmh >= 50:
            hazard = max(hazard, 0.82)
        elif wind_kmh >= 30:
            hazard = min(1.0, hazard + 0.15)

    return (round(max(0.0, min(1.0, hazard)), 3), desc)


@dataclass(frozen=True)
class WeatherSnapshot:
    status: str  # "live" | "stale" | "unavailable"
    hazard_value: float | None
    quality: float
    condition: str
    temperature_c: float | None
    precipitation_mm: float | None
    wind_speed_kmh: float | None
    visibility_m: float | None
    weather_code: int | None
    observed_at: str | None
    expires_at: str | None
    source_id: str = "src-open-meteo"
    is_synthetic: bool = False
    error: str | None = None


class WeatherService:
    """Thread-friendly in-memory cached Open-Meteo client with TTL & fallback."""

    def __init__(
        self,
        lat: float,
        lon: float,
        ttl_sec: int = 5400,
        enabled: bool = True,
    ) -> None:
        self.lat = lat
        self.lon = lon
        self.ttl_sec = max(60, ttl_sec)
        self.enabled = enabled
        self._cached: WeatherSnapshot | None = None
        self._cached_at_mono: float = 0.0
        self._last_fail_mono: float = 0.0

    def _unavailable(self, reason: str) -> WeatherSnapshot:
        return WeatherSnapshot(
            status="unavailable",
            hazard_value=None,
            quality=0.0,
            condition="Live weather unavailable",
            temperature_c=None,
            precipitation_mm=None,
            wind_speed_kmh=None,
            visibility_m=None,
            weather_code=None,
            observed_at=None,
            expires_at=None,
            error=reason,
        )

    def get_current(self, *, force_refresh: bool = False) -> WeatherSnapshot:
        if not self.enabled:
            return self._unavailable("Live weather disabled by configuration.")

        now_mono = time.monotonic()
        if (
            not force_refresh
            and self._cached is not None
            and (now_mono - self._cached_at_mono) < self.ttl_sec
        ):
            return self._cached

        # Back off briefly after a failed network call so routing stays fast (<5 ms).
        if not force_refresh and self._last_fail_mono > 0 and (now_mono - self._last_fail_mono) < 120:
            if self._cached is not None:
                return self._mark_stale(self._cached, "Using cached weather during provider backoff.")
            return self._unavailable("Weather provider temporarily unreachable (backoff active).")

        params: dict[str, Any] = {
            "latitude": round(self.lat, 4),
            "longitude": round(self.lon, 4),
            "current": "temperature_2m,precipitation,weather_code,wind_speed_10m,visibility",
            "timezone": "Asia/Kolkata",
        }

        try:
            with httpx.Client(timeout=4.0) as client:
                resp = client.get(OPEN_METEO_URL, params=params)
                resp.raise_for_status()
                payload = resp.json()
            current = payload.get("current") or {}
            code = current.get("weather_code")
            precip = current.get("precipitation")
            wind = current.get("wind_speed_10m")
            vis = current.get("visibility")
            temp = current.get("temperature_2m")

            hazard, desc = compute_weather_hazard(
                weather_code=int(code) if code is not None else None,
                precipitation_mm=float(precip) if precip is not None else None,
                visibility_m=float(vis) if vis is not None else None,
                wind_kmh=float(wind) if wind is not None else None,
            )

            now_utc = datetime.now(timezone.utc)
            expires_utc = now_utc + timedelta(seconds=self.ttl_sec)
            # Coarse city-scale resolution limits quality to 0.78 (per Core Doc 02 §3)
            snap = WeatherSnapshot(
                status="live",
                hazard_value=hazard,
                quality=0.78,
                condition=desc,
                temperature_c=None if temp is None else round(float(temp), 1),
                precipitation_mm=None if precip is None else round(float(precip), 2),
                wind_speed_kmh=None if wind is None else round(float(wind), 1),
                visibility_m=None if vis is None else round(float(vis), 0),
                weather_code=None if code is None else int(code),
                observed_at=now_utc.isoformat(),
                expires_at=expires_utc.isoformat(),
            )
            self._cached = snap
            self._cached_at_mono = now_mono
            self._last_fail_mono = 0.0
            return snap
        except Exception as exc:
            self._last_fail_mono = now_mono
            logger.warning("Open-Meteo weather fetch failed: %s", exc)
            if self._cached is not None:
                return self._mark_stale(self._cached, str(exc))
            return self._unavailable(f"Could not reach Open-Meteo: {type(exc).__name__}")

    def _mark_stale(self, prev: WeatherSnapshot, reason: str) -> WeatherSnapshot:
        return WeatherSnapshot(
            status="stale",
            hazard_value=prev.hazard_value,
            quality=round(max(0.0, prev.quality * 0.5), 3),  # Degrade quality when stale
            condition=f"{prev.condition} (cached/stale)",
            temperature_c=prev.temperature_c,
            precipitation_mm=prev.precipitation_mm,
            wind_speed_kmh=prev.wind_speed_kmh,
            visibility_m=prev.visibility_m,
            weather_code=prev.weather_code,
            observed_at=prev.observed_at,
            expires_at=prev.expires_at,
            error=reason,
        )
