"""Deterministic retry decisions and exponential delay calculation."""

from __future__ import annotations

import random

RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}


def is_retryable_status(status_code: int) -> bool:
    return status_code in RETRYABLE_STATUS_CODES


def retry_delay(attempt: int, retry_after: str | None = None, *, jitter: bool = True) -> float:
    if retry_after:
        try:
            return max(0.0, float(retry_after))
        except ValueError:
            pass
    base = min(30.0, 0.5 * (2 ** max(0, attempt - 1)))
    return base + (random.uniform(0, base * 0.25) if jitter else 0.0)
