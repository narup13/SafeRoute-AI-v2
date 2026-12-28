"""Supabase JWT verification (JWKS-first asymmetric ES256/RS256) & DB-backed RBAC for FastAPI.

Security guarantees:
  - Modern Supabase asymmetric signing keys verified via JWKS (`ES256`, `RS256`).
  - Legacy `HS256` is rejected with 401 when only JWKS is configured (prevents algorithm downgrade).
  - Strictly validates cryptographic signature, expiration (`exp`), issuer (`iss`), and audience (`aud`).
  - Rejects `alg: none`, unknown algorithms, missing `kid` on asymmetric tokens, and missing `sub`.
  - Fails closed (503) if issuer/JWKS cannot be determined or if JWKS endpoint is temporarily unreachable.
  - Authoritative role is ALWAYS loaded from the database `user_profiles` table —
    never trusted from client-editable JWT metadata or request bodies.
  - Supports roles: guest (unauthenticated), user, moderator, admin.
"""

from __future__ import annotations

import logging
import secrets
import time
from dataclasses import dataclass
from typing import Any

import jwt
from fastapi import Header, HTTPException, Request, status
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientConnectionError, PyJWKClientError

import app.config as cfg

logger = logging.getLogger("saferoute.auth")

ASYMMETRIC_ALGS: tuple[str, ...] = ("ES256", "RS256")
_JWKS_CACHE: dict[str, PyJWKClient] = {}
_JWKS_LAST_FORCED_REFRESH: dict[str, float] = {}
_JWKS_REFRESH_COOLDOWN_SEC: float = 60.0


@dataclass(frozen=True)
class AuthenticatedActor:
    user_id: str
    role: str  # "user" | "moderator" | "admin"
    email: str | None = None
    email_verified: bool = False
    auth_method: str = "supabase_jwt"  # "supabase_jwt" | "break_glass_key"


def _effective_settings():
    return cfg.settings


def _get_expected_issuer(settings) -> str:
    if settings.supabase_jwt_issuer.strip():
        return settings.supabase_jwt_issuer.strip().rstrip("/")
    if settings.supabase_url.strip():
        return f"{settings.supabase_url.strip().rstrip('/')}/auth/v1"
    return ""


def _get_jwks_url(settings) -> str:
    explicit = getattr(settings, "supabase_jwks_url", "").strip()
    if explicit:
        return explicit
    base = settings.supabase_url.strip().rstrip("/")
    if base:
        return f"{base}/auth/v1/.well-known/jwks.json"
    return ""


def _get_jwks_client(settings) -> PyJWKClient | None:
    jwks_url = _get_jwks_url(settings)
    if not jwks_url:
        return None
    # Guard against accidental insecure HTTP JWKS endpoints in production
    if getattr(settings, "environment", "development").lower() == "production" and not jwks_url.startswith("https://"):
        logger.error("Refusing insecure non-HTTPS JWKS URL in production: %s", jwks_url)
        return None
    ttl = max(60, int(getattr(settings, "supabase_jwks_cache_ttl_sec", 3600)))
    client = _JWKS_CACHE.get(jwks_url)
    if client is None:
        client = PyJWKClient(
            jwks_url,
            cache_jwk_set=True,
            lifespan=ttl,
            timeout=5,
            headers={"User-Agent": "SafeRouteAI-FastAPI/1.0"},
        )
        _JWKS_CACHE[jwks_url] = client
    return client


def clear_jwks_cache() -> None:
    """Clear cached PyJWKClient instances (useful for tests or key-rotation tooling)."""
    _JWKS_CACHE.clear()
    _JWKS_LAST_FORCED_REFRESH.clear()


def is_supabase_auth_configured(settings=None) -> bool:
    s = settings or _effective_settings()
    has_jwks = bool(_get_jwks_url(s))
    allow_legacy = bool(getattr(s, "allow_legacy_hs256_jwt", False))
    has_legacy_hs256 = allow_legacy and bool(s.supabase_jwt_secret.strip())
    return bool(has_jwks or has_legacy_hs256)


def decode_and_verify_supabase_jwt(token: str, settings=None) -> dict[str, Any]:
    """Verify Supabase access token signature (JWKS-first ES256/RS256), exp, iss, and aud."""
    s = settings or _effective_settings()
    expected_iss = _get_expected_issuer(s)
    expected_aud = (s.supabase_jwt_audience or "authenticated").strip()
    leeway = max(0, int(getattr(s, "supabase_jwt_leeway_sec", 10)))

    if not expected_iss:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "AUTH_NOT_CONFIGURED",
                "message": "SUPABASE_URL or SUPABASE_JWT_ISSUER must be set to validate token issuer.",
            },
        )

    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_TOKEN", "message": "Malformed authentication token."},
        ) from exc

    alg = str(header.get("alg", "")).upper()
    if alg in ("", "NONE"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_TOKEN_ALG", "message": "Unsigned tokens are rejected."},
        )

    decode_kwargs: dict[str, Any] = {
        "issuer": expected_iss,
        "audience": expected_aud,
        "leeway": leeway,
        "options": {
            "require": ["exp", "sub", "aud", "iss"],
            "verify_signature": True,
            "verify_exp": True,
            "verify_aud": True,
            "verify_iss": True,
        },
    }

    try:
        if alg in ASYMMETRIC_ALGS:
            jwks = _get_jwks_client(s)
            if jwks is None:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail={
                        "code": "AUTH_NOT_CONFIGURED",
                        "message": "SUPABASE_URL or SUPABASE_JWKS_URL is required for JWKS verification.",
                    },
                )
            kid = header.get("kid")
            if not kid:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail={"code": "MISSING_KEY_ID", "message": "Asymmetric JWT missing key id (kid) header."},
                )
            try:
                signing_key = jwks.get_signing_key_from_jwt(token)
            except PyJWKClientConnectionError as exc:
                logger.warning("Failed to fetch Supabase JWKS endpoint: %s", type(exc).__name__)
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail={
                        "code": "JWKS_UNAVAILABLE",
                        "message": "Authentication signing keys are temporarily unavailable. Please retry.",
                    },
                ) from exc
            except PyJWKClientError as exc:
                # Key rotation recovery: force-refresh JWKS at most once per cooldown window
                # before rejecting an unrecognized kid (prevents DoS amplification).
                jwks_url = _get_jwks_url(s)
                now_mono = time.monotonic()
                last_ref = _JWKS_LAST_FORCED_REFRESH.get(jwks_url)
                cooldown_elapsed = last_ref is None or (now_mono - last_ref) >= _JWKS_REFRESH_COOLDOWN_SEC 
                if jwks_url and hasattr(jwks, "get_jwk_set") and cooldown_elapsed:
                    _JWKS_LAST_FORCED_REFRESH[jwks_url] = now_mono
                    try:
                        jwks.get_jwk_set(refresh=True)
                        signing_key = jwks.get_signing_key_from_jwt(token)
                    except PyJWKClientConnectionError as conn_exc:
                        raise HTTPException(
                            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail={
                                "code": "JWKS_UNAVAILABLE",
                                "message": "Authentication signing keys are temporarily unavailable. Please retry.",
                            },
                        ) from conn_exc
                    except PyJWKClientError:
                        raise HTTPException(
                            status_code=status.HTTP_401_UNAUTHORIZED,
                            detail={"code": "UNKNOWN_KEY_ID", "message": "Token signing key (kid) is not recognized."},
                        ) from exc
                else:
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail={"code": "UNKNOWN_KEY_ID", "message": "Token signing key (kid) is not recognized."},
                    ) from exc

            # Guard against algorithm confusion if the JWK advertises a specific alg
            jwk_alg = str(getattr(signing_key, "algorithm_name", "") or "").upper()
            if jwk_alg and jwk_alg != alg:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail={
                        "code": "INVALID_TOKEN_ALG",
                        "message": "Token algorithm does not match signing key algorithm.",
                    },
                )

            # Pin strictly to the verified asymmetric algorithm (never mix HS256 into algorithms list).
            claims = jwt.decode(token, signing_key.key, algorithms=[alg], **decode_kwargs)

        elif alg == "HS256":
            allow_legacy = bool(getattr(s, "allow_legacy_hs256_jwt", False))
            secret = s.supabase_jwt_secret.strip()
            if not allow_legacy or not secret:
                # Reject legacy HS256 tokens unless explicitly enabled (default FALSE — prevents trust
                # in any compromised/leftover legacy JWT secret).
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail={
                        "code": "INVALID_TOKEN_ALG",
                        "message": "Legacy HS256 tokens are rejected; asymmetric JWKS signing key required.",
                    },
                )
            claims = jwt.decode(token, secret, algorithms=["HS256"], **decode_kwargs)

        else:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "UNSUPPORTED_TOKEN_ALG", "message": f"Unsupported JWT algorithm '{alg}'."},
            )
    except HTTPException:
        raise
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "TOKEN_EXPIRED", "message": "Session expired. Please sign in again."},
        ) from exc
    except jwt.InvalidIssuerError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_ISSUER", "message": "Token issuer verification failed."},
        ) from exc
    except jwt.InvalidAudienceError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_AUDIENCE", "message": "Token audience verification failed."},
        ) from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_TOKEN", "message": "Invalid authentication token signature."},
        ) from exc

    sub = str(claims.get("sub", "")).strip()
    if not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_TOKEN", "message": "Token missing subject (sub) claim."},
        )
    return claims


def _build_actor_from_claims(claims: dict[str, Any], request: Request) -> AuthenticatedActor:
    user_id = str(claims["sub"])
    email = claims.get("email")
    user_meta = claims.get("user_metadata") or {}
    email_verified = bool(claims.get("email_confirmed_at") or user_meta.get("email_verified", False))
    display_name = user_meta.get("display_name") or (
        email.split("@")[0] if isinstance(email, str) and "@" in email else None
    )

    # Always resolve authoritative role from database — NEVER trust JWT client metadata!
    db = request.app.state.db
    profile = db.ensure_user_profile(user_id, display_name=display_name)
    role = str(profile.get("role", "user"))
    if role not in ("user", "moderator", "admin"):
        role = "user"
    return AuthenticatedActor(
        user_id=user_id,
        role=role,
        email=str(email) if email else None,
        email_verified=email_verified,
        auth_method="supabase_jwt",
    )


def _extract_bearer(authorization: str | None) -> str | None:
    if not authorization:
        return None
    if not authorization.lower().startswith("bearer "):
        return None
    token = authorization[7:].strip()
    return token or None


def get_optional_user(
    request: Request,
    authorization: str | None = Header(default=None),
) -> AuthenticatedActor | None:
    """Attach authenticated user if a valid Supabase JWT is sent; otherwise treat as Guest."""
    token = _extract_bearer(authorization)
    if not token:
        return None
    s = _effective_settings()
    if not is_supabase_auth_configured(s):
        return None
    try:
        claims = decode_and_verify_supabase_jwt(token, s)
    except HTTPException:
        return None
    return _build_actor_from_claims(claims, request)


def require_authenticated_user(
    request: Request,
    authorization: str | None = Header(default=None),
) -> AuthenticatedActor:
    """Require a valid, verified Supabase JWT (any role: user | moderator | admin)."""
    s = _effective_settings()
    if not is_supabase_auth_configured(s):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "AUTH_NOT_CONFIGURED",
                "message": "Supabase Auth is not configured on the server (set SUPABASE_URL / SUPABASE_JWKS_URL).",
            },
        )
    token = _extract_bearer(authorization)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "Authentication required. Please sign in."},
        )
    claims = decode_and_verify_supabase_jwt(token, s)
    return _build_actor_from_claims(claims, request)


def require_roles(*allowed_roles: str):
    """Dependency enforcing DB-backed RBAC (break-glass key DISABLED by default)."""

    def _checker(
        request: Request,
        authorization: str | None = Header(default=None),
    ) -> AuthenticatedActor:
        s = _effective_settings()
        break_glass_enabled = bool(getattr(s, "enable_break_glass_key", False))
        break_glass = s.moderator_api_key.strip() if break_glass_enabled else ""
        supa_ready = is_supabase_auth_configured(s)

        if not supa_ready and not break_glass:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "code": "MODERATOR_AUTH_NOT_CONFIGURED",
                    "message": "Configure Supabase Auth to enable moderator endpoints (break-glass key is disabled).",
                },
            )

        token = _extract_bearer(authorization)
        if not token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "UNAUTHORIZED", "message": "Missing Bearer authentication token."},
            )

        # Emergency break-glass static key — ONLY honored when ENABLE_BREAK_GLASS_KEY=true
        if break_glass and secrets.compare_digest(token, break_glass):
            if "moderator" in allowed_roles or "admin" in allowed_roles:
                logger.warning(
                    "SECURITY AUDIT: Break-glass MODERATOR_API_KEY used for %s %s",
                    request.method,
                    request.url.path,
                )
                return AuthenticatedActor(
                    user_id="break-glass-admin",
                    role="admin",
                    email=None,
                    email_verified=True,
                    auth_method="break_glass_key",
                )

        if not supa_ready:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "FORBIDDEN", "message": "Invalid moderator token."},
            )

        claims = decode_and_verify_supabase_jwt(token, s)
        actor = _build_actor_from_claims(claims, request)
        if actor.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "FORBIDDEN",
                    "message": f"Requires role {' or '.join(allowed_roles)}. Current role: '{actor.role}'.",
                },
            )
        return actor

    return _checker


require_moderator_or_admin = require_roles("moderator", "admin")
require_admin = require_roles("admin")
