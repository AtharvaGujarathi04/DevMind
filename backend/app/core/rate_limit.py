"""In-process sliding-window rate limiter.

Adequate for a single API process. For multi-replica deployments swap `RateLimiter` for a
Redis-backed implementation behind the same `check` interface (documented in docs/security.md).
"""

import time
from collections import defaultdict, deque

from fastapi import Request

from app.core.config import get_settings
from app.core.errors import RateLimitedError


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, limit: int, window_seconds: float = 60.0) -> None:
        now = time.monotonic()
        hits = self._hits[key]
        while hits and now - hits[0] > window_seconds:
            hits.popleft()
        if len(hits) >= limit:
            retry = max(1, int(window_seconds - (now - hits[0])))
            raise RateLimitedError(f"Rate limit exceeded. Retry in {retry}s.", details={"retry_after": retry})
        hits.append(now)

    def reset(self) -> None:
        self._hits.clear()


limiter = RateLimiter()


def client_key(request: Request) -> str:
    # Behind a trusted reverse proxy configure uvicorn --proxy-headers so request.client is the real IP.
    return request.client.host if request.client else "unknown"


def rate_limit(bucket: str, per_minute_setting: str):
    """Dependency factory: `Depends(rate_limit("auth", "rate_limit_auth_per_minute"))`."""

    async def _dep(request: Request) -> None:
        s = get_settings()
        if not s.rate_limit_enabled:
            return
        limiter.check(f"{bucket}:{client_key(request)}", getattr(s, per_minute_setting))

    return _dep
