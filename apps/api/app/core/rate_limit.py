"""In-memory sliding-window rate limiter for auth and PIN endpoints."""

import math
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, status


class SlidingWindowRateLimiter:
    """Thread-safe bounded sliding-window request limiter keyed by IP / identifier / device."""

    def __init__(self, *, max_tracked_keys: int = 5000) -> None:
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._max_tracked_keys = max_tracked_keys

    def _prune_stale_locked(self, now: float, window_seconds: int) -> None:
        cutoff = now - window_seconds
        stale = [
            k
            for k, q in self._hits.items()
            if not q or q[-1] <= cutoff
        ]
        for k in stale:
            del self._hits[k]
        if len(self._hits) >= self._max_tracked_keys:
            excess = len(self._hits) - (self._max_tracked_keys // 2)
            for k in list(self._hits.keys())[:excess]:
                del self._hits[k]

    def check(self, key: str, *, limit: int, window_seconds: int) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            if key not in self._hits and len(self._hits) >= self._max_tracked_keys:
                self._prune_stale_locked(now, window_seconds)
            q = self._hits[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                retry_after = max(1, math.ceil(q[0] + window_seconds - now))
                return False, retry_after
            q.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


rate_limiter = SlidingWindowRateLimiter()


def enforce_rate_limit(key: str, *, limit: int, window_seconds: int) -> None:
    allowed, retry_after = rate_limiter.check(key, limit=limit, window_seconds=window_seconds)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many attempts. Try again in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )
