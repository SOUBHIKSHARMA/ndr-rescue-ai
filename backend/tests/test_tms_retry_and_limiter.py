"""Pure-logic tests: no network, and a fake clock so they run instantly."""
import random
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

from app.tms.rate_limiter import RateLimiter
from app.tms.retry import MAX_RETRY_AFTER_SECONDS, backoff_delay, next_delay, parse_retry_after


class FakeClock:
    """Time only moves when someone 'sleeps', so tests are instant and deterministic."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


# ---------- Retry-After ----------

def test_retry_after_in_seconds():
    assert parse_retry_after("5") == 5.0


def test_retry_after_as_http_date():
    now = datetime(2026, 12, 22, 12, 0, 0, tzinfo=timezone.utc)
    header = format_datetime(now + timedelta(seconds=30), usegmt=True)
    assert parse_retry_after(header, now=now) == 30.0


def test_retry_after_missing_or_garbage_is_ignored():
    assert parse_retry_after(None) is None
    assert parse_retry_after("soon-ish") is None


def test_huge_retry_after_is_capped():
    assert next_delay(1, retry_after_header="99999") == MAX_RETRY_AFTER_SECONDS


# ---------- Backoff ----------

def test_backoff_grows_exponentially_with_jitter_and_cap():
    rng = random.Random(42)
    for attempt, ceiling in [(1, 1), (2, 2), (3, 4), (4, 8), (10, 30)]:
        delay = backoff_delay(attempt, base=1.0, cap=30.0, rng=rng)
        assert ceiling * 0.5 <= delay <= ceiling


def test_retry_after_wins_over_backoff():
    assert next_delay(5, retry_after_header="3") == 3.0


# ---------- Rate limiter ----------

def test_limiter_allows_25_then_waits_for_the_window():
    clock = FakeClock()
    limiter = RateLimiter(max_calls=25, period_seconds=60, clock=clock.time, sleep=clock.sleep)
    for _ in range(25):
        assert limiter.acquire("tenant-a") == 0.0
    waited = limiter.acquire("tenant-a")  # 26th call must wait ~60 s
    assert 59.9 <= waited <= 60.1


def test_limiter_never_exceeds_25_in_any_60_second_window():
    clock = FakeClock()
    limiter = RateLimiter(max_calls=25, period_seconds=60, clock=clock.time, sleep=clock.sleep)
    call_times = []
    for _ in range(120):
        limiter.acquire("tenant-a")
        call_times.append(clock.now)
    for start in call_times:
        in_window = [t for t in call_times if start <= t < start + 60]
        assert len(in_window) <= 25


def test_limiter_is_separate_per_tenant():
    clock = FakeClock()
    limiter = RateLimiter(max_calls=2, period_seconds=60, clock=clock.time, sleep=clock.sleep)
    limiter.acquire("tenant-a")
    limiter.acquire("tenant-a")
    assert limiter.acquire("tenant-b") == 0.0  # another tenant's key has its own budget


def test_penalize_after_429_blocks_that_tenant():
    clock = FakeClock()
    limiter = RateLimiter(max_calls=25, period_seconds=60, clock=clock.time, sleep=clock.sleep)
    limiter.penalize("tenant-a", 10)
    assert 9.9 <= limiter.acquire("tenant-a") <= 10.1