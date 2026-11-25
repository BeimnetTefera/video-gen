"""Retries with exponential backoff for every network call.

3 attempts, waiting 1 s then 2 s (plus a little jitter). Errors that retrying
can't fix (a wrong key, a used-up daily quota) stop immediately, so we don't
burn time or quota.
"""

from __future__ import annotations

import random
import re
import time
from typing import Callable, TypeVar

T = TypeVar("T")


class PermanentError(Exception):
    """Retrying won't help, e.g. HTTP 400/401/403 or an invalid prompt."""


class QuotaExceeded(PermanentError):
    """The free daily allowance is used up. Stop cleanly; resume from cache later."""


class RateLimited(Exception):
    """Too many requests per minute. Retry after the wait the server asked for."""

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


MAX_SERVER_WAIT_S = 90.0


def server_wait(resp, message: str = "") -> float | None:
    """Seconds the server asked us to wait: Retry-After header, or 'retry in 43s' in the message."""
    header = getattr(resp, "headers", {}) or {}
    value = header.get("Retry-After") if hasattr(header, "get") else None
    if value:
        try:
            return float(value)
        except ValueError:
            pass
    m = re.search(r"retry (?:in|after) (\d+(?:\.\d+)?)\s*s", message, re.I)
    return float(m.group(1)) if m else None


def with_retries(
    fn: Callable[[], T],
    *,
    attempts: int = 3,
    base_delay: float = 1.0,
    factor: float = 2.0,
    jitter: float = 0.1,
    on_failure: Callable[[int, Exception, float | None], None] | None = None,
    sleep: Callable[[float], None] | None = None,
) -> T:
    """Call fn() until it succeeds or attempts run out.

    on_failure(attempt, error, wait_s) is called after every failed attempt,
    with wait_s=None when giving up, so the caller can log each failure.
    """
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except PermanentError as e:
            if on_failure:
                on_failure(attempt, e, None)
            raise
        except Exception as e:  # noqa: BLE001 - network calls fail in many ways
            last = attempt == attempts
            wait = None if last else base_delay * factor ** (attempt - 1) * (1 + random.uniform(0, jitter))
            if wait is not None and getattr(e, "retry_after", None):
                wait = max(wait, min(float(e.retry_after) + 1.0, MAX_SERVER_WAIT_S))   # honour the server
            if on_failure:
                on_failure(attempt, e, wait)
            if last:
                raise
            (sleep or time.sleep)(wait)   # looked up at call time, so tests can patch it
    raise AssertionError("unreachable")
