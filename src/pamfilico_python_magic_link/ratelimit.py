"""Fixed-window rate limits: ``"3/15m"`` = 3 hits per 15 minutes. Redis for real, memory for tests."""

from __future__ import annotations

import re
import threading
import time
from typing import Protocol

_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_rule(rule: str) -> tuple[int, int]:
    """``"3/15m"`` → (3, 900). ``"20/h"`` → (20, 3600)."""
    m = re.fullmatch(r"\s*(\d+)\s*/\s*(\d*)\s*([smhd])\s*", rule)
    if not m:
        raise ValueError(f"bad rate rule {rule!r} (want e.g. '3/15m', '20/h')")
    return int(m.group(1)), int(m.group(2) or 1) * _UNITS[m.group(3)]


class RateLimiter(Protocol):
    def hit(self, key: str, rule: str) -> int | None:
        """Count one hit. → None if allowed, else seconds until the window resets."""


class MemoryRateLimiter:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._windows: dict[str, tuple[float, int]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, rule: str) -> int | None:
        limit, window = parse_rule(rule)
        now = self._clock()
        with self._lock:
            start, count = self._windows.get(key, (now, 0))
            if now - start >= window:
                start, count = now, 0
            count += 1
            self._windows[key] = (start, count)
        return None if count <= limit else max(1, int(window - (now - start)))


class RedisRateLimiter:
    def __init__(self, redis, prefix: str = "magiclink:rl:"):
        self._redis = redis
        self._prefix = prefix

    def hit(self, key: str, rule: str) -> int | None:
        limit, window = parse_rule(rule)
        k = f"{self._prefix}{key}:{rule}"
        count = int(self._redis.incr(k))
        if count == 1:
            self._redis.expire(k, window)
        if count <= limit:
            return None
        ttl = self._redis.ttl(k)
        return int(ttl) if ttl and ttl > 0 else window
