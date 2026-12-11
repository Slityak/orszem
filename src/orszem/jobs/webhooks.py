"""RQ-feladat: egy webhook-kézbesítési kísérlet. Az újrapróbálást a DB vezérli."""

import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import structlog
from rq import get_current_job
from sqlalchemy import select
from sqlalchemy.orm import Session

from orszem.core import metrics
from orszem.core.config import get_settings
from orszem.core.db import session_scope
from orszem.core.logging import get_logger
from orszem.core.models import WebhookDelivery
from orszem.domain.allowlist import TargetNotAllowedError, system_resolver, validate_target
from orszem.domain.backoff import (
    DELIVERY_FAILED,
    DELIVERY_PENDING,
    DELIVERY_SUCCEEDED,
    plan_after_failure,
)
from orszem.domain.webhooks import EVENT_HEADER

log = get_logger(__name__)


def send(url: str, event: str, payload: dict[str, Any]) -> str | None:
    """Elküldi a webhookot; siker esetén None, hiba esetén a hiba szövege."""
    settings = get_settings()
    try:
        validate_target(url, settings.target_allowlist, system_resolver)
    except TargetNotAllowedError as exc:
        return f"target not allowed: {exc}"
    try:
        response = httpx.post(
            url,
            json=payload,
            timeout=settings.webhook_timeout_seconds,
            follow_redirects=False,
            headers={EVENT_HEADER: event, "User-Agent": settings.check_user_agent},
        )
    except httpx.HTTPError as exc:
        return f"{type(exc).__name__}: {exc}"[:500]
    if 200 <= response.status_code < 300:
        return None
    return f"HTTP {response.status_code}"


def record_attempt(
    session: Session, delivery_id: uuid.UUID, error: str | None, now: datetime
) -> str | None:
    """A kísérlet eredményének rögzítése; visszaadja az új állapotot (vagy None, ha nincs sor).

    Csak `pending` sort módosít: ha közben más (pl. kézi retry) hozzányúlt, nem írjuk felül.
    """
    settings = get_settings()
    delivery = session.execute(
        select(WebhookDelivery).where(WebhookDelivery.id == delivery_id).with_for_update()
    ).scalar_one_or_none()
    if delivery is None or delivery.status != DELIVERY_PENDING:
        return None

    if error is None:
        delivery.status = DELIVERY_SUCCEEDED
        delivery.attempts += 1
        delivery.last_error = None
        return DELIVERY_SUCCEEDED

    plan = plan_after_failure(
        delivery.attempts,
        settings.webhook_max_attempts,
        settings.webhook_backoff_base_seconds,
        now,
    )
    delivery.status = plan.status
    delivery.attempts = plan.attempts
    delivery.last_error = error
    if plan.next_attempt_at is not None:
        delivery.next_attempt_at = plan.next_attempt_at
    return plan.status


def deliver_webhook(delivery_id: str) -> None:
    job = get_current_job()
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(job_id=job.id if job else None, delivery_id=delivery_id)
    delivery_uuid = uuid.UUID(delivery_id)

    with session_scope() as session:
        delivery = session.get(WebhookDelivery, delivery_uuid)
        if delivery is None or delivery.status != DELIVERY_PENDING:
            log.info("delivery_skipped", reason="missing or not pending")
            return
        url, event, payload = delivery.url, delivery.event, dict(delivery.payload)
        structlog.contextvars.bind_contextvars(monitor_id=payload.get("monitor", {}).get("id"))

    error = send(url, event, payload)

    with session_scope() as session:
        status = record_attempt(session, delivery_uuid, error, datetime.now(UTC))

    if status is None:
        return
    metric_status = "retry" if status == DELIVERY_PENDING else status
    metrics.WEBHOOK_DELIVERIES.labels(status=metric_status).inc()
    if status == DELIVERY_FAILED:
        log.error("delivery_dead_lettered", error=error, event_type=event)
    elif status == DELIVERY_PENDING:
        log.warning("delivery_retry_scheduled", error=error, event_type=event)
    else:
        log.info("delivery_succeeded", event_type=event)
