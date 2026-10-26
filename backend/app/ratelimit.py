"""In-memory sliding-window rate limiting.

Limits apply per process. Run a single API instance, or replace the limiter with a shared
store (e.g. Redis) before scaling out.
"""

import math
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

from app.config import settings


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._windows: dict[str, float] = {}
        self._lock = threading.Lock()
        self._ops = 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
            self._windows.clear()

    def hit(self, key: str, limit: int, window: float, now: float | None = None) -> tuple[bool, int]:
        """Record an attempt. Returns (allowed, retry_after_seconds)."""
        now = time.monotonic() if now is None else now
        with self._lock:
            queue = self._hits[key]
            self._windows[key] = window
            while queue and queue[0] <= now - window:
                queue.popleft()
            if len(queue) >= limit:
                return False, max(1, math.ceil(queue[0] + window - now))
            queue.append(now)
            self._ops += 1
            if self._ops % 1000 == 0:
                self._collect(now)
            return True, 0

    def _collect(self, now: float) -> None:
        for key in list(self._hits):
            queue = self._hits[key]
            window = self._windows.get(key, 0)
            while queue and queue[0] <= now - window:
                queue.popleft()
            if not queue:
                del self._hits[key]
                self._windows.pop(key, None)


limiter = SlidingWindowLimiter()


def enforce(key: str, limit: int, window: float) -> None:
    if not settings.rate_limit_enabled:
        return
    allowed, retry_after = limiter.hit(key, limit, window)
    if not allowed:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many requests. Please slow down.",
            headers={"Retry-After": str(retry_after)},
        )


def client_ip(request: Request) -> str:
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def limit_register(request: Request) -> None:
    enforce(f"register:{client_ip(request)}", settings.rate_limit_register_per_hour, 3600)


def limit_login(request: Request) -> None:
    enforce(f"login-ip:{client_ip(request)}", settings.rate_limit_login_per_15min, 900)
