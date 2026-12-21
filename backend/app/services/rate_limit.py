"""Rate limiters: Upstash Redis REST distributed limiter with local sliding-window fallback.

Configure UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN in production for multi-instance
rate limiting. If unset or unreachable, falls back cleanly to in-memory sliding window.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict, deque

import httpx

logger = logging.getLogger("saferoute.ratelimit")


class SlidingWindowRateLimiter:
    backend = "memory"

    def __init__(self, max_requests: int, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        bucket = self._hits[key]
        cutoff = now - self.window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_requests:
            return False
        bucket.append(now)
        return True


class UpstashRedisRateLimiter:
    """Serverless-friendly distributed fixed-window limiter using Upstash Redis REST API."""

    backend = "upstash_redis"

    def __init__(
        self,
        rest_url: str,
        rest_token: str,
        namespace: str,
        max_requests: int,
        window_seconds: int = 60,
    ) -> None:
        self.rest_url = rest_url.rstrip("/")
        self.rest_token = rest_token
        self.namespace = namespace
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._fallback = SlidingWindowRateLimiter(max_requests, window_seconds)

    def allow(self, key: str) -> bool:
        window_id = int(time.time() // self.window_seconds)
        redis_key = f"sr:rl:{self.namespace}:{key}:{window_id}"
        pipeline = [
            ["INCR", redis_key],
            ["EXPIRE", redis_key, self.window_seconds + 5],
        ]
        try:
            with httpx.Client(timeout=1.5) as client:
                resp = client.post(
                    f"{self.rest_url}/pipeline",
                    headers={"Authorization": f"Bearer {self.rest_token}"},
                    json=pipeline,
                )
                resp.raise_for_status()
                body = resp.json()
            count = int(body[0]["result"])
            return count <= self.max_requests
        except Exception as exc:
            logger.warning("Upstash Redis limiter unavailable (%s); falling back to memory.", type(exc).__name__)
            return self._fallback.allow(key)


def create_rate_limiter(
    namespace: str,
    max_requests: int,
    window_seconds: int = 60,
    *,
    upstash_url: str = "",
    upstash_token: str = "",
) -> SlidingWindowRateLimiter | UpstashRedisRateLimiter:
    if upstash_url.strip() and upstash_token.strip():
        return UpstashRedisRateLimiter(
            rest_url=upstash_url.strip(),
            rest_token=upstash_token.strip(),
            namespace=namespace,
            max_requests=max_requests,
            window_seconds=window_seconds,
        )
    return SlidingWindowRateLimiter(max_requests=max_requests, window_seconds=window_seconds)
