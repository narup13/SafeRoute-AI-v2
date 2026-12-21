"""Bounded place-search geocoding proxy (local landmarks -> Photon -> Nominatim) with TTL cache."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger("saferoute.geocode")

PHOTON_URL = "https://photon.komoot.io/api/"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "SafeRouteAI-NaviSentinels/1.0 (decision-support pilot)"


@dataclass(frozen=True)
class GeocodeSuggestion:
    id: str
    name: str
    subtitle: str
    lat: float
    lon: float
    source: str  # "landmark" | "photon" | "nominatim"


class GeocodeService:
    def __init__(
        self,
        *,
        min_lat: float,
        max_lat: float,
        min_lon: float,
        max_lon: float,
        enabled: bool = True,
        cache_ttl_sec: int = 3600,
    ) -> None:
        self.min_lat = min_lat
        self.max_lat = max_lat
        self.min_lon = min_lon
        self.max_lon = max_lon
        self.enabled = enabled
        self.cache_ttl_sec = cache_ttl_sec
        self._cache: dict[str, tuple[float, list[GeocodeSuggestion]]] = {}

    def _in_bounds(self, lat: float, lon: float) -> bool:
        return self.min_lat <= lat <= self.max_lat and self.min_lon <= lon <= self.max_lon

    def search(
        self,
        query: str,
        landmarks: list[dict[str, Any]],
        limit: int = 6,
    ) -> list[GeocodeSuggestion]:
        q = query.strip()
        if len(q) < 2:
            return []

        q_lower = q.lower()
        results: list[GeocodeSuggestion] = []

        # 1. Instant local pilot landmark matches (works offline & guarantees pilot coverage)
        for lm in landmarks:
            name = str(lm.get("name", ""))
            short = str(lm.get("short_label", ""))
            desc = str(lm.get("description", ""))
            if q_lower in name.lower() or q_lower in short.lower() or q_lower in desc.lower():
                results.append(
                    GeocodeSuggestion(
                        id=str(lm["id"]),
                        name=name,
                        subtitle=desc or "Pilot landmark",
                        lat=round(float(lm["lat"]), 5),
                        lon=round(float(lm["lon"]), 5),
                        source="landmark",
                    )
                )

        if not self.enabled or len(results) >= limit:
            return results[:limit]

        # 2. Check in-memory TTL cache for external queries
        now = time.monotonic()
        cached = self._cache.get(q_lower)
        if cached and (now - cached[0]) < self.cache_ttl_sec:
            ext = cached[1]
        else:
            ext = self._query_photon(q, limit=limit)
            if not ext:
                ext = self._query_nominatim(q, limit=limit)
            if len(self._cache) >= 200:
                oldest_key = min(self._cache, key=lambda k: self._cache[k][0])
                self._cache.pop(oldest_key, None)
            self._cache[q_lower] = (now, ext)

        # Merge deduplicated by proximity (~30 m)
        for item in ext:
            if any(
                abs(item.lat - existing.lat) < 0.0003 and abs(item.lon - existing.lon) < 0.0003
                for existing in results
            ):
                continue
            results.append(item)
            if len(results) >= limit:
                break
        return results[:limit]

    def _query_photon(self, query: str, limit: int) -> list[GeocodeSuggestion]:
        params = {
            "q": query,
            "lat": round((self.min_lat + self.max_lat) / 2, 4),
            "lon": round((self.min_lon + self.max_lon) / 2, 4),
            "bbox": f"{self.min_lon},{self.min_lat},{self.max_lon},{self.max_lat}",
            "limit": limit,
        }
        try:
            with httpx.Client(timeout=3.5, headers={"User-Agent": USER_AGENT}) as client:
                resp = client.get(PHOTON_URL, params=params)
                resp.raise_for_status()
                data = resp.json()
            out: list[GeocodeSuggestion] = []
            for idx, feat in enumerate(data.get("features", [])):
                coords = feat.get("geometry", {}).get("coordinates", [])
                if len(coords) < 2:
                    continue
                lon, lat = float(coords[0]), float(coords[1])
                if not self._in_bounds(lat, lon):
                    continue
                props = feat.get("properties", {})
                name = str(props.get("name") or props.get("street") or query)
                parts = [
                    str(props.get(k))
                    for k in ("street", "district", "suburb", "city")
                    if props.get(k) and str(props.get(k)) != name
                ]
                out.append(
                    GeocodeSuggestion(
                        id=f"photon-{props.get('osm_id', idx)}",
                        name=name,
                        subtitle=", ".join(parts[:3]) or "Chhatrapati Sambhajinagar",
                        lat=round(lat, 5),
                        lon=round(lon, 5),
                        source="photon",
                    )
                )
            return out
        except Exception as exc:
            logger.debug("Photon geocode lookup failed: %s", exc)
            return []

    def _query_nominatim(self, query: str, limit: int) -> list[GeocodeSuggestion]:
        params = {
            "q": query,
            "format": "jsonv2",
            "limit": limit,
            "countrycodes": "in",
            "bounded": 1,
            "viewbox": f"{self.min_lon},{self.max_lat},{self.max_lon},{self.min_lat}",
        }
        try:
            with httpx.Client(timeout=3.5, headers={"User-Agent": USER_AGENT}) as client:
                resp = client.get(NOMINATIM_URL, params=params)
                resp.raise_for_status()
                items = resp.json()
            out: list[GeocodeSuggestion] = []
            for idx, item in enumerate(items if isinstance(items, list) else []):
                lat = float(item["lat"])
                lon = float(item["lon"])
                if not self._in_bounds(lat, lon):
                    continue
                display = str(item.get("display_name", query))
                chunks = [c.strip() for c in display.split(",") if c.strip()]
                out.append(
                    GeocodeSuggestion(
                        id=f"nom-{item.get('place_id', idx)}",
                        name=chunks[0] if chunks else display,
                        subtitle=", ".join(chunks[1:4]) or "Chhatrapati Sambhajinagar",
                        lat=round(lat, 5),
                        lon=round(lon, 5),
                        source="nominatim",
                    )
                )
            return out
        except Exception as exc:
            logger.debug("Nominatim geocode lookup failed: %s", exc)
            return []
