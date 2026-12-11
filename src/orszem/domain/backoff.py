"""Webhook-újrapróbálás: exponenciális visszalépés, DB-vezérelten (ADR-0003)."""

from dataclasses import dataclass
from datetime import datetime, timedelta

DELIVERY_PENDING = "pending"
DELIVERY_SUCCEEDED = "succeeded"
DELIVERY_FAILED = "failed"

MAX_DELAY_SECONDS = 3600.0


def retry_delay_seconds(base_seconds: float, attempts: int) -> float:
    """`base * 2^attempts`, felülről korlátozva, hogy ne nőjön a végtelenbe."""
    if attempts < 0:
        raise ValueError("attempts nem lehet negatív")
    return float(min(base_seconds * (2**attempts), MAX_DELAY_SECONDS))


@dataclass(frozen=True)
class RetryPlan:
    status: str
    attempts: int
    next_attempt_at: datetime | None


def plan_after_failure(
    attempts_so_far: int, max_attempts: int, base_seconds: float, now: datetime
) -> RetryPlan:
    """Egy sikertelen kísérlet után: újrapróbálás vagy végleges `failed` (dead letter)."""
    attempts = attempts_so_far + 1
    if attempts >= max_attempts:
        return RetryPlan(DELIVERY_FAILED, attempts, None)
    delay = timedelta(seconds=retry_delay_seconds(base_seconds, attempts))
    return RetryPlan(DELIVERY_PENDING, attempts, now + delay)
