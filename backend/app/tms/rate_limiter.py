"""Client-side rate limiter: at most N calls per rolling window, per TMS tenant.

The TMS allows 30 requests/minute per key. We cap ourselves at 25 to leave headroom,
because the sandbox is fragile and we were asked not to break it.
"""
import threading
import time
from collections import deque
from collections.abc import Callable


class RateLimiter:
    def __init__(
        self,
        max_calls: int = 25,
        period_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.max_calls = max_calls
        self.period = period_seconds
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._calls: dict[str, deque[float]] = {}
        self._blocked_until: dict[str, float] = {}

    def acquire(self, tenant_ref: str) -> float:
        """Block until a call is allowed for this tenant. Returns how many seconds we waited."""
        waited = 0.0
        while True:
            with self._lock:
                now = self._clock()
                calls = self._calls.setdefault(tenant_ref, deque())
                while calls and now - calls[0] >= self.period:
                    calls.popleft()
                blocked_until = self._blocked_until.get(tenant_ref, 0.0)
                if now >= blocked_until and len(calls) < self.max_calls:
                    calls.append(now)
                    return waited
                wait = max(
                    blocked_until - now,
                    (calls[0] + self.period - now) if len(calls) >= self.max_calls else 0.0,
                    0.01,
                )
            self._sleep(wait)
            waited += wait

    def penalize(self, tenant_ref: str, seconds: float) -> None:
        """After a 429, pause ALL calls for this tenant until Retry-After has passed (the limit is per key)."""
        with self._lock:
            until = self._clock() + seconds
            self._blocked_until[tenant_ref] = max(self._blocked_until.get(tenant_ref, 0.0), until)