"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_ENV_PATH = ROOT_DIR / ".env"
DEFAULT_SNAPSHOT_PATH = ROOT_DIR / "data" / "fixtures" / "demo_graph_snapshot.json"
DEFAULT_DB_PATH = ROOT_DIR / "data" / "runtime" / "saferoute.sqlite"

# Load root .env reliably regardless of current working directory.
# override=False guarantees deployment/container/OS environment variables ALWAYS take precedence.
if DEFAULT_ENV_PATH.exists():
    load_dotenv(dotenv_path=DEFAULT_ENV_PATH, override=False)


def _parse_csv(value: str, default: list[str]) -> list[str]:
    if not value:
        return default
    return [item.strip() for item in value.split(",") if item.strip()]


@dataclass(frozen=True)
class Settings:
    app_name: str = "SafeRoute AI API"
    app_version: str = "1.0.0"
    api_prefix: str = "/api/v1"
    model_version: str = "carre-v1.0.0-baseline"
    data_mode: str = field(default_factory=lambda: os.getenv("DATA_MODE", "demo"))
    snapshot_path: Path = field(
        default_factory=lambda: Path(os.getenv("SNAPSHOT_PATH", str(DEFAULT_SNAPSHOT_PATH)))
    )
    sqlite_path: Path = field(
        default_factory=lambda: Path(os.getenv("SQLITE_PATH", str(DEFAULT_DB_PATH)))
    )
    # Optional Supabase / Neon PostgreSQL + PostGIS connection URL (overrides SQLite when set)
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", ""))
    auto_run_migrations: bool = field(
        default_factory=lambda: os.getenv("AUTO_RUN_MIGRATIONS", "true").lower() in ("1", "true", "yes")
    )
    # Break-glass Bearer token for emergency admin access — DISABLED by default for security!
    enable_break_glass_key: bool = field(
        default_factory=lambda: os.getenv("ENABLE_BREAK_GLASS_KEY", "false").lower() in ("1", "true", "yes")
    )
    moderator_api_key: str = field(default_factory=lambda: os.getenv("MODERATOR_API_KEY", ""))
    # Supabase Auth JWT verification settings (backend-only; NEVER expose secret keys in frontend)
    supabase_url: str = field(default_factory=lambda: os.getenv("SUPABASE_URL", ""))
    # Modern Supabase API keys (replace legacy anon / service_role keys)
    supabase_publishable_key: str = field(default_factory=lambda: os.getenv("SUPABASE_PUBLISHABLE_KEY", ""))
    supabase_secret_key: str = field(default_factory=lambda: os.getenv("SUPABASE_SECRET_KEY", ""))
    # Modern asymmetric signing keys (ES256 / RS256 via JWKS — MANDATORY default after key rotation)
    supabase_jwks_url: str = field(default_factory=lambda: os.getenv("SUPABASE_JWKS_URL", ""))
    supabase_jwt_issuer: str = field(default_factory=lambda: os.getenv("SUPABASE_JWT_ISSUER", ""))
    supabase_jwt_audience: str = field(default_factory=lambda: os.getenv("SUPABASE_JWT_AUDIENCE", "authenticated"))
    supabase_jwks_cache_ttl_sec: int = field(
        default_factory=lambda: int(os.getenv("SUPABASE_JWKS_CACHE_TTL_SEC", "600"))
    )
    supabase_jwt_leeway_sec: int = field(
        default_factory=lambda: int(os.getenv("SUPABASE_JWT_LEEWAY_SEC", "10"))
    )
    # Legacy HS256 kill-switch — MUST remain false so any leftover compromised secret is ignored!
    allow_legacy_hs256_jwt: bool = field(
        default_factory=lambda: os.getenv("ALLOW_LEGACY_HS256_JWT", "false").lower() in ("1", "true", "yes")
    )
    # Deprecated legacy HS256 secret (remove from .env after revocation!)
    supabase_jwt_secret: str = field(default_factory=lambda: os.getenv("SUPABASE_JWT_SECRET", ""))
    published_snapshots_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv("PUBLISHED_SNAPSHOTS_DIR", str(ROOT_DIR / "data" / "runtime" / "snapshots"))
        )
    )
    # Optional dedicated OSM pedestrian graph for walk mode (built via prepare_graph.py --mode walk)
    walk_snapshot_path: Path = field(
        default_factory=lambda: Path(
            os.getenv("WALK_SNAPSHOT_PATH", str(ROOT_DIR / "data" / "runtime" / "osm_csn_walk.json"))
        )
    )
    # Bounded pilot area: Chhatrapati Sambhajinagar (Aurangabad), India
    pilot_min_lat: float = field(default_factory=lambda: float(os.getenv("PILOT_MIN_LAT", "19.8400")))
    pilot_max_lat: float = field(default_factory=lambda: float(os.getenv("PILOT_MAX_LAT", "19.9150")))
    pilot_min_lon: float = field(default_factory=lambda: float(os.getenv("PILOT_MIN_LON", "75.2950")))
    pilot_max_lon: float = field(default_factory=lambda: float(os.getenv("PILOT_MAX_LON", "75.3900")))
    max_snap_distance_m: float = field(
        default_factory=lambda: float(os.getenv("MAX_SNAP_DISTANCE_M", "1200.0"))
    )
    cors_origins: list[str] = field(
        default_factory=lambda: _parse_csv(
            os.getenv("CORS_ORIGINS", ""),
            (
                []
                if os.getenv("ENVIRONMENT", "development").lower() == "production"
                else [
                    "http://localhost:5173",
                    "http://127.0.0.1:5173",
                    "http://localhost:4173",
                    "http://127.0.0.1:4173",
                ]
            ),
        )
    )
    rate_limit_compare_per_min: int = field(
        default_factory=lambda: int(os.getenv("RATE_LIMIT_COMPARE_PER_MIN", "60"))
    )
    rate_limit_reports_per_min: int = field(
        default_factory=lambda: int(os.getenv("RATE_LIMIT_REPORTS_PER_MIN", "10"))
    )
    rate_limit_geocode_per_min: int = field(
        default_factory=lambda: int(os.getenv("RATE_LIMIT_GEOCODE_PER_MIN", "30"))
    )
    # Phase 1 live external feeds (optional, graceful fallback, no API keys required)
    enable_live_weather: bool = field(
        default_factory=lambda: os.getenv("ENABLE_LIVE_WEATHER", "true").lower() in ("1", "true", "yes")
    )
    weather_cache_ttl_sec: int = field(
        default_factory=lambda: int(os.getenv("WEATHER_CACHE_TTL_SEC", "5400"))  # 90 min
    )
    enable_external_geocoding: bool = field(
        default_factory=lambda: os.getenv("ENABLE_EXTERNAL_GEOCODING", "true").lower() in ("1", "true", "yes")
    )
    # Phase 4: Production hardening & optional calibrated ML weights
    environment: str = field(default_factory=lambda: os.getenv("ENVIRONMENT", "development"))
    upstash_redis_rest_url: str = field(default_factory=lambda: os.getenv("UPSTASH_REDIS_REST_URL", ""))
    upstash_redis_rest_token: str = field(default_factory=lambda: os.getenv("UPSTASH_REDIS_REST_TOKEN", ""))
    sentry_dsn: str = field(default_factory=lambda: os.getenv("SENTRY_DSN", ""))
    calibrated_weights_path: str = field(default_factory=lambda: os.getenv("CALIBRATED_WEIGHTS_PATH", ""))
    # Optional Cloudflare Turnstile secret key for bot protection on POST /api/v1/reports
    turnstile_secret_key: str = field(default_factory=lambda: os.getenv("TURNSTILE_SECRET_KEY", ""))
    facilities_override_path: Path = field(
        default_factory=lambda: Path(
            os.getenv("FACILITIES_PATH", str(ROOT_DIR / "data" / "runtime" / "osm_facilities.json"))
        )
    )
    # CARRE baseline parameters (Core Doc 02 §3)
    carre_lambda_default: float = 2.0
    carre_mu_default: float = 0.5
    carre_prior: float = 0.5
    confidence_min_threshold: float = 60.0
    confidence_comparability_gap: float = 15.0
    evidence_coverage_gap_threshold: float = 0.25


settings = Settings()
