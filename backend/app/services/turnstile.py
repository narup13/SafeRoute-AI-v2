"""Server-side Cloudflare Turnstile validation with replay protection & prod test-key guard.

Security guarantees:
  - Rejects official Cloudflare test secret keys in `ENVIRONMENT=production` (503 misconfig).
  - Prevents single-use token replay by caching SHA-256 hashes of redeemed tokens (10-min TTL).
  - Never logs raw secret keys or raw tokens.
  - Handles missing (403), invalid/expired (403), replayed (403), and provider outage (503).
"""

from __future__ import annotations

import hashlib
import logging
import time

import httpx
from fastapi import HTTPException, status

logger = logging.getLogger("saferoute.turnstile")

TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"

# Official Cloudflare dummy/test secret keys — NEVER allowed in production!
OFFICIAL_TEST_SECRET_KEYS: frozenset[str] = frozenset(
    {
        "1x0000000000000000000000000000000AA",  # always passes
        "2x0000000000000000000000000000000AA",  # always fails
        "3x0000000000000000000000000000000AA",  # forces token-already-spent
    }
)

TOKEN_REPLAY_TTL_SEC = 600  # 10 min (exceeds Turnstile's 5-min token validity)
_MAX_TRACKED_TOKENS = 5000
_USED_TOKENS: dict[str, float] = {}


def clear_replay_cache() -> None:
    """Clear redeemed token hash cache (used by tests)."""
    _USED_TOKENS.clear()


def _prune_expired(now: float) -> None:
    if len(_USED_TOKENS) < 200:
        return
    cutoff = now - TOKEN_REPLAY_TTL_SEC
    stale = [h for h, ts in _USED_TOKENS.items() if ts < cutoff]
    for h in stale:
        _USED_TOKENS.pop(h, None)
    if len(_USED_TOKENS) > _MAX_TRACKED_TOKENS:
        # Evict oldest hashes cleanly
        for h, _ in sorted(_USED_TOKENS.items(), key=lambda kv: kv[1])[: len(_USED_TOKENS) - _MAX_TRACKED_TOKENS]:
            _USED_TOKENS.pop(h, None)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verify_turnstile_token(
    token: str | None,
    remote_ip: str,
    *,
    secret_key: str,
    environment: str = "development",
) -> None:
    secret = (secret_key or "").strip()
    if not secret:
        return

    # Prevent official Cloudflare dummy test keys from ever being accepted in production!
    if environment.lower() == "production" and secret in OFFICIAL_TEST_SECRET_KEYS:
        logger.error("Refusing official Cloudflare Turnstile test secret key in production.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "BOT_CHECK_MISCONFIGURED",
                "message": "Bot protection is misconfigured on the server.",
            },
        )

    clean_tok = (token or "").strip()
    if not clean_tok:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "BOT_CHECK_REQUIRED",
                "message": "Complete the anti-bot verification before submitting a hazard report.",
            },
        )

    now = time.monotonic()
    _prune_expired(now)
    tok_hash = _hash_token(clean_tok)
    if tok_hash in _USED_TOKENS and (now - _USED_TOKENS[tok_hash]) < TOKEN_REPLAY_TTL_SEC:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "BOT_CHECK_REPLAYED",
                "message": "Verification token was already used. Please refresh the challenge and retry.",
            },
        )

    try:
        with httpx.Client(timeout=4.0) as client:
            resp = client.post(
                TURNSTILE_VERIFY_URL,
                data={"secret": secret, "response": clean_tok, "remoteip": remote_ip},
            )
            resp.raise_for_status()
            body = resp.json()
    except Exception as exc:
        logger.warning("Turnstile verification request failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "BOT_CHECK_UNAVAILABLE",
                "message": "Could not verify anti-bot check. Please retry shortly.",
            },
        ) from exc

    error_codes = body.get("error-codes") or []
    if "timeout-or-duplicate" in error_codes:
        _USED_TOKENS[tok_hash] = now
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "BOT_CHECK_EXPIRED_OR_USED",
                "message": "Verification expired or was already redeemed. Please try again.",
            },
        )

    if not bool(body.get("success", False)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "BOT_CHECK_FAILED",
                "message": "Anti-bot verification failed. Please refresh and try again.",
            },
        )

    # Mark token hash as redeemed so it cannot be replayed twice!
    _USED_TOKENS[tok_hash] = now
