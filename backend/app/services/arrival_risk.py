"""Arrival-Time Risk Assessment & Time-Dependent Routing (SafeRoute AI v2.0 Phase 5).

Uses segment-level estimated arrival times and Open-Meteo hourly forecast grids.
Design rules:
  - Purely deterministic weather-risk heuristics — STRICTLY separate from future ML models
    (`model_type = 'deterministic_heuristic'`, `is_ml_model = False`).
  - NEVER infers actual road flooding solely from rainfall (`flood_inferred = False`).
  - Accounts for forecast resolution (hourly), fetch freshness, and lead-time uncertainty.
  - Caches forecast grids per coarse lat/lon cell and handles provider outages gracefully
    (stale cache with degraded quality or explicit 'unavailable' — never fabricates clear weather).
"""

from __future__ import annotations

import heapq
import logging
import math
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import networkx as nx

from app.risk.mobility_profiles import get_mobility_profile
from app.routing.engine import EdgeKeyTuple, build_geojson_coordinates, get_prepared_graph
from app.routing.risk_router import is_edge_accessible
from app.services.weather_service import OPEN_METEO_URL, wmo_code_hazard

logger = logging.getLogger("saferoute.arrival_risk")


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _parse_iso_utc(ts: str | None) -> datetime | None:
    if not ts:
        return None
    text = str(ts).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return _ensure_utc(datetime.fromisoformat(text))
    except ValueError:
        return None


@dataclass(frozen=True)
class WeatherHeuristicConfig:
    """Configurable deterministic weather-risk heuristic parameters (non-ML)."""

    rain_heavy_mm_h: float = 10.0
    rain_moderate_mm_h: float = 4.0
    rain_light_mm_h: float = 1.0
    vis_low_m: float = 500.0
    vis_mid_m: float = 1500.0
    vis_caution_m: float = 4000.0
    wind_high_kmh: float = 50.0
    wind_gust_kmh: float = 30.0
    prob_boost_max: float = 0.12
    base_resolution_quality: float = 0.78  # hourly city-grid forecast cap
    lead_time_half_life_hours: float = 36.0
    fetch_freshness_half_life_hours: float = 3.0
    missing_weather_prior: float = 0.50
    cache_ttl_sec: int = 3600
    alpha_weather: float = 2.0
    beta_uncertainty: float = 0.4
    model_type: str = "deterministic_heuristic"
    is_ml_model: bool = False

    def __post_init__(self) -> None:
        for name in (
            "prob_boost_max",
            "base_resolution_quality",
            "lead_time_half_life_hours",
            "fetch_freshness_half_life_hours",
            "missing_weather_prior",
            "alpha_weather",
            "beta_uncertainty",
        ):
            val = float(getattr(self, name))
            if not math.isfinite(val) or val < 0.0:
                raise ValueError(f"{name} must be finite and >= 0 (got {val!r}).")
        if not (0.0 <= self.missing_weather_prior <= 1.0):
            raise ValueError("missing_weather_prior must be in [0, 1].")


@dataclass(frozen=True)
class HourlyForecastSlot:
    valid_time: str
    precipitation_mm: float | None = None
    precipitation_probability: float | None = None
    visibility_m: float | None = None
    wind_speed_kmh: float | None = None
    weather_code: int | None = None
    temperature_c: float | None = None
    is_fixture: bool = False


@dataclass(frozen=True)
class ForecastGrid:
    lat: float
    lon: float
    fetched_at: str | None
    source_status: str  # "live" | "stale" | "unavailable" | "fixture"
    resolution: str
    slots: tuple[HourlyForecastSlot, ...]
    source_id: str = "src-open-meteo-hourly"
    is_fixture: bool = False
    error: str | None = None

    def slot_for_time(self, target_dt: datetime, max_gap_minutes: int = 90) -> HourlyForecastSlot | None:
        """Return nearest hourly slot within max_gap_minutes, or None if outside horizon."""
        if not self.slots:
            return None
        tgt = _ensure_utc(target_dt)
        best_slot: HourlyForecastSlot | None = None
        best_diff = float("inf")
        for s in self.slots:
            sdt = _parse_iso_utc(s.valid_time)
            if sdt is None:
                continue
            diff_min = abs((sdt - tgt).total_seconds()) / 60.0
            if diff_min < best_diff:
                best_diff = diff_min
                best_slot = s
        if best_slot is None or best_diff > max_gap_minutes:
            return None
        return best_slot


@dataclass(frozen=True)
class ArrivalWeatherRisk:
    arrival_time: str
    forecast_valid_time: str | None
    fetched_at: str | None
    source_status: str
    resolution: str
    condition: str
    weather_hazard: float  # [0, 1] heuristic proxy (missing prior 0.50 when unavailable)
    quality: float  # [0, 1]
    uncertainty: float  # [0, 1]
    lead_time_hours: float
    precipitation_mm: float | None
    precipitation_probability: float | None
    visibility_m: float | None
    wind_speed_kmh: float | None
    temperature_c: float | None
    is_fixture: bool
    flood_inferred: bool  # Always False — rainfall NEVER infers actual flooding
    is_ml_model: bool     # Always False — deterministic heuristic only
    limitations: tuple[str, ...]


def compute_arrival_weather_risk(
    grid: ForecastGrid,
    arrival_time: datetime,
    *,
    config: WeatherHeuristicConfig | None = None,
    reference_time: datetime | None = None,
) -> ArrivalWeatherRisk:
    """Evaluate deterministic weather-risk heuristic for a segment's arrival time."""
    cfg = config or WeatherHeuristicConfig()
    arr_utc = _ensure_utc(arrival_time)
    ref_utc = _ensure_utc(reference_time) if reference_time else datetime.now(timezone.utc)
    lead_hours = max(0.0, (arr_utc - ref_utc).total_seconds() / 3600.0)

    limitations: list[str] = [
        "Hourly coarse-grid weather heuristic — not a trained ML model or crash probability.",
        "Rainfall proxy does NOT confirm actual road flooding or waterlogging.",
    ]

    if grid.source_status == "unavailable" or not grid.slots:
        limitations.append("Weather forecast unavailable; neutral prior 0.50 applied (not zero risk).")
        return ArrivalWeatherRisk(
            arrival_time=arr_utc.isoformat(),
            forecast_valid_time=None,
            fetched_at=grid.fetched_at,
            source_status="unavailable",
            resolution=grid.resolution,
            condition="Forecast unavailable",
            weather_hazard=cfg.missing_weather_prior,
            quality=0.0,
            uncertainty=1.0,
            lead_time_hours=round(lead_hours, 2),
            precipitation_mm=None,
            precipitation_probability=None,
            visibility_m=None,
            wind_speed_kmh=None,
            temperature_c=None,
            is_fixture=grid.is_fixture,
            flood_inferred=False,
            is_ml_model=False,
            limitations=tuple(limitations),
        )

    slot = grid.slot_for_time(arr_utc)
    if slot is None:
        limitations.append("Arrival time falls outside the available forecast horizon; neutral prior 0.50 applied.")
        return ArrivalWeatherRisk(
            arrival_time=arr_utc.isoformat(),
            forecast_valid_time=None,
            fetched_at=grid.fetched_at,
            source_status="out_of_horizon",
            resolution=grid.resolution,
            condition="Outside forecast horizon",
            weather_hazard=cfg.missing_weather_prior,
            quality=0.0,
            uncertainty=1.0,
            lead_time_hours=round(lead_hours, 2),
            precipitation_mm=None,
            precipitation_probability=None,
            visibility_m=None,
            wind_speed_kmh=None,
            temperature_c=None,
            is_fixture=grid.is_fixture,
            flood_inferred=False,
            is_ml_model=False,
            limitations=tuple(limitations),
        )

    base_hazard, desc = wmo_code_hazard(slot.weather_code)
    hazard = base_hazard

    if slot.precipitation_mm is not None and slot.precipitation_mm > 0:
        if slot.precipitation_mm >= cfg.rain_heavy_mm_h:
            hazard = max(hazard, 0.88)
        elif slot.precipitation_mm >= cfg.rain_moderate_mm_h:
            hazard = max(hazard, 0.72)
        elif slot.precipitation_mm >= cfg.rain_light_mm_h:
            hazard = max(hazard, 0.56)
        else:
            hazard = max(hazard, 0.40)

    if slot.visibility_m is not None:
        if slot.visibility_m < cfg.vis_low_m:
            hazard = max(hazard, 0.85)
        elif slot.visibility_m < cfg.vis_mid_m:
            hazard = max(hazard, 0.65)
        elif slot.visibility_m < cfg.vis_caution_m:
            hazard = max(hazard, 0.45)

    if slot.wind_speed_kmh is not None:
        if slot.wind_speed_kmh >= cfg.wind_high_kmh:
            hazard = max(hazard, 0.82)
        elif slot.wind_speed_kmh >= cfg.wind_gust_kmh:
            hazard = min(1.0, hazard + 0.15)

    if slot.precipitation_probability is not None:
        prob = max(0.0, min(100.0, float(slot.precipitation_probability)))
        hazard = min(1.0, hazard + (prob / 100.0) * cfg.prob_boost_max)

    # Quality decays with BOTH fetch age and forecast lead time
    lead_decay = math.exp(-lead_hours * math.log(2.0) / max(1.0, cfg.lead_time_half_life_hours))
    fetched_dt = _parse_iso_utc(grid.fetched_at)
    if fetched_dt is not None:
        age_hours = max(0.0, (ref_utc - fetched_dt).total_seconds() / 3600.0)
        fresh_decay = math.exp(-age_hours * math.log(2.0) / max(0.5, cfg.fetch_freshness_half_life_hours))
    else:
        fresh_decay = 0.60

    quality = cfg.base_resolution_quality * lead_decay * fresh_decay
    if grid.source_status == "stale":
        quality *= 0.5
        limitations.append("Using cached/stale forecast due to provider outage; quality degraded.")
    if slot.is_fixture or grid.is_fixture:
        limitations.append("SYNTHETIC TEST FIXTURE — not live Open-Meteo data.")
    if slot.precipitation_mm is not None and slot.precipitation_mm >= cfg.rain_moderate_mm_h:
        limitations.append("Elevated rainfall increases wet-surface proxy only; actual flooding is NOT inferred.")

    q_clamped = round(max(0.0, min(1.0, quality)), 3)
    return ArrivalWeatherRisk(
        arrival_time=arr_utc.isoformat(),
        forecast_valid_time=slot.valid_time,
        fetched_at=grid.fetched_at,
        source_status=grid.source_status,
        resolution=grid.resolution,
        condition=desc,
        weather_hazard=round(max(0.0, min(1.0, hazard)), 3),
        quality=q_clamped,
        uncertainty=round(1.0 - q_clamped, 3),
        lead_time_hours=round(lead_hours, 2),
        precipitation_mm=slot.precipitation_mm,
        precipitation_probability=slot.precipitation_probability,
        visibility_m=slot.visibility_m,
        wind_speed_kmh=slot.wind_speed_kmh,
        temperature_c=slot.temperature_c,
        is_fixture=bool(slot.is_fixture or grid.is_fixture),
        flood_inferred=False,
        is_ml_model=False,
        limitations=tuple(limitations),
    )


class OpenMeteoForecastService:
    """Grid-cached hourly Open-Meteo forecast fetcher with outage backoff & stale fallback."""

    def __init__(
        self,
        *,
        ttl_sec: int = 3600,
        enabled: bool = True,
        timeout_sec: float = 5.0,
    ) -> None:
        self.ttl_sec = max(60, int(ttl_sec))
        self.enabled = enabled
        self.timeout_sec = timeout_sec
        self._cache: dict[tuple[float, float], tuple[float, ForecastGrid]] = {}
        self._fail_mono: dict[tuple[float, float], float] = {}

    @staticmethod
    def _cell_key(lat: float, lon: float) -> tuple[float, float]:
        # ~0.1 deg (~11 km) matches Open-Meteo's actual global/regional forecast resolution,
        # preventing dozens of redundant HTTP calls along a single city trip.
        return (round(float(lat), 1), round(float(lon), 1))

    def get_grid(self, lat: float, lon: float, *, force_refresh: bool = False) -> ForecastGrid:
        key = self._cell_key(lat, lon)
        if not self.enabled:
            return ForecastGrid(
                lat=key[0],
                lon=key[1],
                fetched_at=None,
                source_status="unavailable",
                resolution="hourly",
                slots=(),
                error="Hourly forecast disabled by configuration.",
            )

        now_mono = time.monotonic()
        cached_entry = self._cache.get(key)
        if not force_refresh and cached_entry is not None and (now_mono - cached_entry[0]) < self.ttl_sec:
            return cached_entry[1]

        last_fail = self._fail_mono.get(key, 0.0)
        if not force_refresh and last_fail > 0 and (now_mono - last_fail) < 120:
            if cached_entry is not None:
                prev = cached_entry[1]
                return ForecastGrid(
                    lat=prev.lat,
                    lon=prev.lon,
                    fetched_at=prev.fetched_at,
                    source_status="stale",
                    resolution=prev.resolution,
                    slots=prev.slots,
                    error="Provider backoff active; serving cached forecast.",
                )
            return ForecastGrid(
                lat=key[0],
                lon=key[1],
                fetched_at=None,
                source_status="unavailable",
                resolution="hourly",
                slots=(),
                error="Open-Meteo temporarily unreachable (backoff active).",
            )

        params: dict[str, Any] = {
            "latitude": key[0],
            "longitude": key[1],
            "hourly": "temperature_2m,precipitation,precipitation_probability,weather_code,wind_speed_10m,visibility",
            "forecast_days": 2,
            "timezone": "UTC",
        }
        try:
            with httpx.Client(timeout=self.timeout_sec) as client:
                resp = client.get(OPEN_METEO_URL, params=params)
                resp.raise_for_status()
                payload = resp.json()

            hourly = payload.get("hourly") or {}
            times = hourly.get("time") or []
            temps = hourly.get("temperature_2m") or []
            precips = hourly.get("precipitation") or []
            probs = hourly.get("precipitation_probability") or []
            codes = hourly.get("weather_code") or []
            winds = hourly.get("wind_speed_10m") or []
            vis_list = hourly.get("visibility") or []

            slots: list[HourlyForecastSlot] = []
            for idx, t_str in enumerate(times):
                iso_t = t_str if (str(t_str).endswith("Z") or "+" in str(t_str)) else f"{t_str}:00+00:00"
                slots.append(
                    HourlyForecastSlot(
                        valid_time=iso_t,
                        temperature_c=None if idx >= len(temps) or temps[idx] is None else round(float(temps[idx]), 1),
                        precipitation_mm=None if idx >= len(precips) or precips[idx] is None else round(float(precips[idx]), 2),
                        precipitation_probability=None if idx >= len(probs) or probs[idx] is None else round(float(probs[idx]), 1),
                        weather_code=None if idx >= len(codes) or codes[idx] is None else int(codes[idx]),
                        wind_speed_kmh=None if idx >= len(winds) or winds[idx] is None else round(float(winds[idx]), 1),
                        visibility_m=None if idx >= len(vis_list) or vis_list[idx] is None else round(float(vis_list[idx]), 0),
                        is_fixture=False,
                    )
                )

            fetched_at = datetime.now(timezone.utc).isoformat()
            grid = ForecastGrid(
                lat=key[0],
                lon=key[1],
                fetched_at=fetched_at,
                source_status="live",
                resolution="hourly",
                slots=tuple(slots),
                is_fixture=False,
            )
            self._cache[key] = (now_mono, grid)
            self._fail_mono.pop(key, None)
            return grid
        except Exception as exc:
            self._fail_mono[key] = now_mono
            logger.warning("Open-Meteo hourly fetch failed for %s: %s", key, exc)
            if cached_entry is not None:
                prev = cached_entry[1]
                return ForecastGrid(
                    lat=prev.lat,
                    lon=prev.lon,
                    fetched_at=prev.fetched_at,
                    source_status="stale",
                    resolution=prev.resolution,
                    slots=prev.slots,
                    error=f"Outage fallback: {type(exc).__name__}",
                )
            return ForecastGrid(
                lat=key[0],
                lon=key[1],
                fetched_at=None,
                source_status="unavailable",
                resolution="hourly",
                slots=(),
                error=f"Could not reach Open-Meteo: {type(exc).__name__}",
            )


class FixtureForecastService:
    """Deterministic forecast provider for tests (clearly tagged is_fixture=True)."""

    def __init__(self, grid: ForecastGrid) -> None:
        self.grid = grid

    def get_grid(self, lat: float, lon: float, *, force_refresh: bool = False) -> ForecastGrid:
        return self.grid


def plan_time_dependent_route(
    graph: nx.MultiDiGraph,
    origin_node: str,
    destination_node: str,
    departure_time: datetime,
    forecast_service: OpenMeteoForecastService | FixtureForecastService,
    *,
    mode: str = "drive",
    config: WeatherHeuristicConfig | None = None,
    reference_time: datetime | None = None,
) -> dict[str, Any] | None:
    """True time-dependent Dijkstra: edge cost uses weather forecast at the segment's arrival time."""
    if origin_node == destination_node:
        return None
    cfg = config or WeatherHeuristicConfig()
    dep_utc = _ensure_utc(departure_time)
    ref_utc = _ensure_utc(reference_time) if reference_time else datetime.now(timezone.utc)
    profile = get_mobility_profile(mode)
    prep = get_prepared_graph(graph)
    if origin_node not in prep.coords or destination_node not in prep.coords:
        return None

    # Pre-check weather multiplier for mode
    w_mult = profile.weather_penalty_multiplier

    # Priority queue: (cumulative_cost, cumulative_time_min, node_id)
    pq: list[tuple[float, float, str]] = [(0.0, 0.0, origin_node)]
    best_cost: dict[str, float] = {origin_node: 0.0}
    arrival_min_map: dict[str, float] = {origin_node: 0.0}
    parent: dict[str, tuple[str, int, float]] = {}
    visited: set[str] = set()

    while pq:
        cost_u, t_u, u = heapq.heappop(pq)
        if u in visited:
            continue
        visited.add(u)
        if u == destination_node:
            break

        u_lat, u_lon = prep.coords[u]
        for v, edge_list in prep.forward.get(u, {}).items():
            if v in visited:
                continue
            v_lat, v_lon = prep.coords[v]
            mid_lat = 0.5 * (u_lat + v_lat)
            mid_lon = 0.5 * (u_lon + v_lon)
            grid = forecast_service.get_grid(mid_lat, mid_lon)

            for ek, data in edge_list:
                if not is_edge_accessible(data, mode):
                    continue
                t_e = max(0.0, float(data["travel_min"]) * profile.speed_multiplier_on_drive_graph)
                mid_arrival = dep_utc + timedelta(minutes=t_u + 0.5 * t_e)
                ar = compute_arrival_weather_risk(
                    grid, mid_arrival, config=cfg, reference_time=ref_utc
                )
                eff_h = min(1.0, ar.weather_hazard * w_mult)
                edge_cost = t_e * (1.0 + cfg.alpha_weather * eff_h + cfg.beta_uncertainty * ar.uncertainty)
                nc = cost_u + edge_cost
                if nc < best_cost.get(v, float("inf")):
                    best_cost[v] = nc
                    arrival_min_map[v] = t_u + t_e
                    parent[v] = (u, ek, t_e)
                    heapq.heappush(pq, (nc, t_u + t_e, v))

    if destination_node not in parent:
        return None

    # Reconstruct path
    edges: list[EdgeKeyTuple] = []
    cur = destination_node
    while cur != origin_node:
        pu, ek, _te = parent[cur]
        edges.append((pu, cur, ek))
        cur = pu
    edges.reverse()

    # Build exact segment-by-segment arrival-time risk timeline
    cum_min = 0.0
    total_dist_m = 0.0
    hazard_weighted = 0.0
    quality_weighted = 0.0
    peak_hazard = 0.0
    peak_time = dep_utc.isoformat()
    all_limitations: set[str] = set()
    fetched_timestamps: set[str] = set()
    source_statuses: set[str] = set()
    is_fixture = False
    timeline: list[dict[str, Any]] = []

    for u, v, k in edges:
        data = graph[u][v][k]
        t_e = max(0.0, float(data["travel_min"]) * profile.speed_multiplier_on_drive_graph)
        len_m = max(0.0, float(data["length_m"]))
        u_lat, u_lon = prep.coords[u]
        v_lat, v_lon = prep.coords[v]
        grid = forecast_service.get_grid(0.5 * (u_lat + v_lat), 0.5 * (u_lon + v_lon))
        seg_arrival = dep_utc + timedelta(minutes=cum_min + 0.5 * t_e)
        ar = compute_arrival_weather_risk(grid, seg_arrival, config=cfg, reference_time=ref_utc)

        cum_min += t_e
        total_dist_m += len_m
        hazard_weighted += ar.weather_hazard * t_e
        quality_weighted += ar.quality * t_e
        if ar.weather_hazard >= peak_hazard:
            peak_hazard = ar.weather_hazard
            peak_time = ar.arrival_time
        all_limitations.update(ar.limitations)
        if ar.fetched_at:
            fetched_timestamps.add(ar.fetched_at)
        source_statuses.add(ar.source_status)
        if ar.is_fixture:
            is_fixture = True

        timeline.append(
            {
                "edge_id": str(data["edge_id"]),
                "name": str(data.get("name", data["edge_id"])),
                "arrival_time": ar.arrival_time,
                "forecast_valid_time": ar.forecast_valid_time,
                "source_status": ar.source_status,
                "condition": ar.condition,
                "weather_hazard": ar.weather_hazard,
                "quality": ar.quality,
                "uncertainty": ar.uncertainty,
                "precipitation_mm": ar.precipitation_mm,
                "precipitation_probability": ar.precipitation_probability,
                "visibility_m": ar.visibility_m,
                "wind_speed_kmh": ar.wind_speed_kmh,
                "temperature_c": ar.temperature_c,
                "flood_inferred": False,
            }
        )

    avg_h = (hazard_weighted / cum_min) if cum_min > 0 else cfg.missing_weather_prior
    avg_q = (quality_weighted / cum_min) if cum_min > 0 else 0.0
    coords = build_geojson_coordinates(graph, tuple(edges))

    return {
        "departure_time": dep_utc.isoformat(),
        "estimated_arrival_time": (dep_utc + timedelta(minutes=cum_min)).isoformat(),
        "mode": mode,
        "algorithm": "time_dependent_dijkstra",
        "model_type": cfg.model_type,
        "is_ml_model": False,
        "flood_inferred": False,
        "is_fixture": is_fixture,
        "travel_min": round(cum_min, 2),
        "distance_km": round(total_dist_m / 1000.0, 3),
        "avg_weather_hazard": round(avg_h, 3),
        "peak_weather_hazard": round(peak_hazard, 3),
        "peak_hazard_time": peak_time,
        "avg_forecast_quality": round(avg_q, 3),
        "source_statuses": sorted(source_statuses),
        "fetched_timestamps": sorted(fetched_timestamps),
        "geometry": {"type": "LineString", "coordinates": coords},
        "edge_ids": [t["edge_id"] for t in timeline],
        "segments": timeline[:8],  # concise UI preview; full route stats cover every edge
        "total_segments": len(timeline),
        "limitations": sorted(all_limitations),
    }


def compare_departure_times(
    graph: nx.MultiDiGraph,
    origin_node: str,
    destination_node: str,
    departure_times: list[datetime],
    forecast_service: OpenMeteoForecastService | FixtureForecastService,
    *,
    mode: str = "drive",
    config: WeatherHeuristicConfig | None = None,
    reference_time: datetime | None = None,
) -> list[dict[str, Any]]:
    """Compare time-dependent routes across multiple candidate departure times."""
    results: list[dict[str, Any]] = []
    baseline_h: float | None = None
    for dep in departure_times:
        plan = plan_time_dependent_route(
            graph,
            origin_node,
            destination_node,
            dep,
            forecast_service,
            mode=mode,
            config=config,
            reference_time=reference_time,
        )
        if plan is None:
            continue
        if baseline_h is None:
            baseline_h = plan["avg_weather_hazard"]
        plan["hazard_delta_vs_first"] = round(plan["avg_weather_hazard"] - baseline_h, 3)
        results.append(plan)
    return results
