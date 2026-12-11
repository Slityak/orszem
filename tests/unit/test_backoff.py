from datetime import UTC, datetime, timedelta

import pytest

from orszem.domain.backoff import (
    DELIVERY_FAILED,
    DELIVERY_PENDING,
    MAX_DELAY_SECONDS,
    plan_after_failure,
    retry_delay_seconds,
)

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(("attempts", "expected"), [(0, 2.0), (1, 4.0), (2, 8.0), (4, 32.0)])
def test_delay_doubles_with_each_attempt(attempts: int, expected: float) -> None:
    assert retry_delay_seconds(2.0, attempts) == expected


def test_delay_is_capped() -> None:
    assert retry_delay_seconds(2.0, 40) == MAX_DELAY_SECONDS


def test_negative_attempts_rejected() -> None:
    with pytest.raises(ValueError, match="negatív"):
        retry_delay_seconds(2.0, -1)


def test_first_failure_schedules_retry_with_backoff() -> None:
    plan = plan_after_failure(0, max_attempts=5, base_seconds=2.0, now=NOW)
    assert plan.status == DELIVERY_PENDING
    assert plan.attempts == 1
    assert plan.next_attempt_at == NOW + timedelta(seconds=4)


def test_last_attempt_becomes_dead_letter() -> None:
    plan = plan_after_failure(4, max_attempts=5, base_seconds=2.0, now=NOW)
    assert plan.status == DELIVERY_FAILED
    assert plan.attempts == 5
    assert plan.next_attempt_at is None


def test_number_of_attempts_before_dead_letter_equals_max_attempts() -> None:
    attempts, statuses = 0, []
    while True:
        plan = plan_after_failure(attempts, max_attempts=3, base_seconds=1.0, now=NOW)
        attempts = plan.attempts
        statuses.append(plan.status)
        if plan.status == DELIVERY_FAILED:
            break
    assert statuses == [DELIVERY_PENDING, DELIVERY_PENDING, DELIVERY_FAILED]
