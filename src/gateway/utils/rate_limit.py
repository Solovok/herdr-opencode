"""Per-user token-bucket rate limiting."""

import time
from dataclasses import dataclass, field


@dataclass
class _Bucket:
    tokens: float
    updated_at: float


@dataclass
class RateLimiter:
    """Simple in-memory token bucket keyed by user ID."""

    requests_per_minute: int = 30
    burst: int = 10
    _buckets: dict[int, _Bucket] = field(default_factory=dict)

    def allow(self, user_id: int) -> bool:
        now = time.monotonic()
        rate = self.requests_per_minute / 60.0
        bucket = self._buckets.get(user_id)
        if bucket is None:
            bucket = _Bucket(tokens=float(self.burst), updated_at=now)
            self._buckets[user_id] = bucket

        elapsed = max(0.0, now - bucket.updated_at)
        bucket.tokens = min(float(self.burst), bucket.tokens + elapsed * rate)
        bucket.updated_at = now

        if bucket.tokens < 1.0:
            return False

        bucket.tokens -= 1.0
        return True
