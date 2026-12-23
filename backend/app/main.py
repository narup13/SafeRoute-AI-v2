"""SafeRoute AI FastAPI application entrypoint."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.data.db import create_database
from app.data.loader import load_snapshot
from app.risk.carre import load_calibrated_weights
from app.routers import admin, arrival_v2, data, emergency_v2, evidence_v2, facilities, hazards_v2, health, live, me, reports, routes, routes_v2
from app.services.arrival_risk import OpenMeteoForecastService
from app.services.emergency_access import EmergencyAccessibilityService
from app.services.hazard_trust import create_hazard_store
from app.services.geocode_service import GeocodeService
from app.services.rate_limit import create_rate_limiter
from app.services.weather_service import WeatherService

logger = logging.getLogger("saferoute")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Optional Sentry error tracking (strictly disables PII & coordinate capture)
    if settings.sentry_dsn.strip():
        try:
            import sentry_sdk  # type: ignore[import-not-found]

            sentry_sdk.init(
                dsn=settings.sentry_dsn.strip(),
                environment=settings.environment,
                send_default_pii=False,
                traces_sample_rate=0.05,
            )
            logger.info("Sentry error tracking initialized (send_default_pii=False).")
        except ImportError:
            logger.warning("SENTRY_DSN is set but sentry-sdk is not installed.")

    # Warn if CORS is wildcard or empty in production
    if settings.environment.lower() == "production":
        if "*" in settings.cors_origins:
            logger.warning("SECURITY WARNING: Wildcard '*' CORS origin is configured in production!")
        elif not settings.cors_origins:
            logger.warning("CONFIG WARNING: CORS_ORIGINS is empty in production; browser requests will be blocked.")

    # Warn if deprecated legacy HS256 secret is still present or explicitly enabled
    if settings.supabase_jwt_secret.strip():
        logger.warning(
            "SECURITY WARNING: SUPABASE_JWT_SECRET is still set in the environment. "
            "Remove it immediately after rotating to asymmetric JWKS signing keys "
            "(ignored because ALLOW_LEGACY_HS256_JWT=%s).",
            settings.allow_legacy_hs256_jwt,
        )
    if settings.allow_legacy_hs256_jwt:
        logger.warning(
            "SECURITY WARNING: ALLOW_LEGACY_HS256_JWT=true is enabled! "
            "Disable this immediately after asymmetric JWKS migration."
        )

    # Optional calibrated ML weights (refuses unvalidated or synthetic artifacts)
    cal_applied, cal_msg = load_calibrated_weights(settings.calibrated_weights_path)
    logger.info("CARRE weights: %s (calibrated=%s)", cal_msg, cal_applied)

    app.state.compare_limiter = create_rate_limiter(
        "compare",
        settings.rate_limit_compare_per_min,
        60,
        upstash_url=settings.upstash_redis_rest_url,
        upstash_token=settings.upstash_redis_rest_token,
    )
    app.state.report_limiter = create_rate_limiter(
        "reports",
        settings.rate_limit_reports_per_min,
        60,
        upstash_url=settings.upstash_redis_rest_url,
        upstash_token=settings.upstash_redis_rest_token,
    )
    app.state.geocode_limiter = create_rate_limiter(
        "geocode",
        settings.rate_limit_geocode_per_min,
        60,
        upstash_url=settings.upstash_redis_rest_url,
        upstash_token=settings.upstash_redis_rest_token,
    )
    center_lat = (settings.pilot_min_lat + settings.pilot_max_lat) / 2.0
    center_lon = (settings.pilot_min_lon + settings.pilot_max_lon) / 2.0
    app.state.weather_service = WeatherService(
        lat=center_lat,
        lon=center_lon,
        ttl_sec=settings.weather_cache_ttl_sec,
        enabled=settings.enable_live_weather,
    )
    app.state.forecast_service = OpenMeteoForecastService(
        ttl_sec=settings.weather_cache_ttl_sec,
        enabled=settings.enable_live_weather,
    )
    app.state.emergency_service = EmergencyAccessibilityService(ttl_sec=600)
    app.state.geocode_service = GeocodeService(
        min_lat=settings.pilot_min_lat,
        max_lat=settings.pilot_max_lat,
        min_lon=settings.pilot_min_lon,
        max_lon=settings.pilot_max_lon,
        enabled=settings.enable_external_geocoding,
    )
    app.state.db = create_database(
        settings.sqlite_path,
        settings.database_url,
        auto_run_migrations=settings.auto_run_migrations,
    )
    app.state.hazard_store = create_hazard_store(
        settings.sqlite_path,
        settings.database_url,
        environment=settings.environment,
    )
    app.state.snapshot_path = settings.snapshot_path
    app.state.active_snapshot_path = settings.snapshot_path
    try:
        snapshot = load_snapshot(
            settings.snapshot_path,
            facilities_override_path=settings.facilities_override_path,
        )
        app.state.snapshot = snapshot
        app.state.db.sync_snapshot_metadata(snapshot.snapshot_meta, snapshot.sources)
        logger.info(
            "Loaded snapshot %s (%d nodes, %d edges, synthetic=%s, db=%s)",
            snapshot.snapshot_meta.get("id"),
            snapshot.graph.number_of_nodes(),
            snapshot.graph.number_of_edges(),
            snapshot.snapshot_meta.get("is_synthetic"),
            app.state.db.backend,
        )
    except Exception as exc:  # pragma: no cover - degraded boot guard
        logger.error("Failed to load graph snapshot: %s", exc)
        app.state.snapshot = None

    # Optional dedicated pedestrian graph for walk mode (Phase 3 multi-mode)
    if settings.walk_snapshot_path.exists():
        try:
            walk_snap = load_snapshot(
                settings.walk_snapshot_path,
                facilities_override_path=settings.facilities_override_path,
            )
            app.state.walk_snapshot = walk_snap
            logger.info(
                "Loaded dedicated walk snapshot %s (%d nodes, %d edges)",
                walk_snap.snapshot_meta.get("id"),
                walk_snap.graph.number_of_nodes(),
                walk_snap.graph.number_of_edges(),
            )
        except Exception as exc:
            logger.warning("Could not load walk snapshot: %s", exc)
            app.state.walk_snapshot = None
    else:
        app.state.walk_snapshot = None
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Confidence-aware road-risk decision support API (CARRE baseline). "
            "Estimates only; never promises a safe journey."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Accept", "Authorization"],
    )

    @app.middleware("http")
    async def security_headers_middleware(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(self)"
        if settings.environment.lower() == "production":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        if isinstance(exc.detail, dict) and "code" in exc.detail:
            payload = {"error": exc.detail}
        else:
            payload = {
                "error": {
                    "code": f"HTTP_{exc.status_code}",
                    "message": str(exc.detail),
                }
            }
        return JSONResponse(status_code=exc.status_code, content=payload)

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
        first_err = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(x) for x in first_err.get("loc", []))
        msg = first_err.get("msg", "Invalid request input.")
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "INVALID_INPUT",
                    "message": f"Invalid input at '{loc}': {msg}" if loc else msg,
                }
            },
        )

    app.include_router(health.router, prefix=settings.api_prefix)
    app.include_router(routes.router, prefix=settings.api_prefix)
    app.include_router(data.router, prefix=settings.api_prefix)
    app.include_router(facilities.router, prefix=settings.api_prefix)
    app.include_router(reports.router, prefix=settings.api_prefix)
    app.include_router(live.router, prefix=settings.api_prefix)
    app.include_router(admin.router, prefix=settings.api_prefix)
    app.include_router(me.router, prefix=settings.api_prefix)
    app.include_router(evidence_v2.router, prefix="/api")
    app.include_router(routes_v2.router, prefix="/api")
    app.include_router(hazards_v2.router, prefix="/api")
    app.include_router(arrival_v2.router, prefix="/api")
    app.include_router(emergency_v2.router, prefix="/api")

    @app.get("/")
    def root() -> dict[str, str]:
        return {
            "service": settings.app_name,
            "version": settings.app_version,
            "docs": "/docs",
            "health": f"{settings.api_prefix}/health",
            "data_mode": settings.data_mode,
        }

    return app


app = create_app()
