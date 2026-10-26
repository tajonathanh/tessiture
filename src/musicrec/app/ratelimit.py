"""In-memory sliding-window rate limiter. Keys (user ids or client IPs) are never logged or persisted."""

import threading
from collections import deque

WINDOW = 60.0
_SWEEP_EVERY = 1000  # calls between sweeps of idle keys, so memory stays bounded


class RateLimiter:
    def __init__(self, limits: dict[str, int]):
        self.limits = dict(limits)
        self._hits: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()
        self._calls = 0

    def allow(self, key: str, route: str, now: float) -> bool:
        """True if this call fits in the route's per-minute budget for key. Routes without a limit always pass."""
        limit = self.limits.get(route)
        if limit is None:
            return True
        with self._lock:
            self._calls += 1
            if self._calls % _SWEEP_EVERY == 0:
                self._sweep(now)
            hits = self._hits.setdefault((route, key), deque())
            while hits and hits[0] <= now - WINDOW:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            return True

    def _sweep(self, now: float) -> None:
        idle = [k for k, h in self._hits.items() if not h or h[-1] <= now - WINDOW]
        for k in idle:
            del self._hits[k]
