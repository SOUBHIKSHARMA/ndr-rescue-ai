"""Retry timing: exponential backoff with jitter, and Retry-After parsing. Pure functions, easy to test."""
import random
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

# 429 = rate limited; 5xx = TMS-side failure (the sandbox returns random 500s). Everything else 4xx is final.
RETRYABLE_STATUS = {429, 500, 502, 503, 504}

# Never wait longer than this for a single Retry-After, so a bad header can't hang a request forever.
MAX_RETRY_AFTER_SECONDS = 120.0


def parse_retry_after(value: str | None, now: datetime | None = None) -> float | None:
    """Retry-After may be a number of seconds ("5") or an HTTP date. Returns seconds to wait, or None."""
    if not value:
        return None
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    return max(0.0, (when - now).total_seconds())


def backoff_delay(attempt: int, base: float = 1.0, cap: float = 30.0, rng: random.Random | None = None) -> float:
    """Exponential backoff with jitter. attempt 1 -> ~1s, 2 -> ~2s, 3 -> ~4s ... never above cap.

    The random 50-100% factor ("jitter") stops many clients from retrying at exactly the same moment.
    """
    exponential = min(cap, base * (2 ** max(0, attempt - 1)))
    return exponential * (rng or random).uniform(0.5, 1.0)


def next_delay(
    attempt: int,
    retry_after_header: str | None = None,
    base: float = 1.0,
    cap: float = 30.0,
    rng: random.Random | None = None,
    now: datetime | None = None,
) -> float:
    """If the TMS told us how long to wait (Retry-After), obey it; otherwise use exponential backoff."""
    retry_after = parse_retry_after(retry_after_header, now)
    if retry_after is not None:
        return min(retry_after, MAX_RETRY_AFTER_SECONDS)
    return backoff_delay(attempt, base=base, cap=cap, rng=rng)