"""RQ-feladat: egy monitor HTTP-ellenőrzése és az incidens-állapotgép léptetése."""

import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
import structlog
from rq import get_current_job
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from orszem.core import metrics
from orszem.core.config import get_settings
from orszem.core.db import session_scope
from orszem.core.logging import get_logger
from orszem.core.models import CheckResult, Incident, Monitor, WebhookDelivery
from orszem.domain.allowlist import TargetNotAllowedError, system_resolver, validate_target
from orszem.domain.incidents import Action, MonitorState, evaluate
from orszem.domain.webhooks import EVENT_OPENED, EVENT_RESOLVED, build_payload

log = get_logger(__name__)


@dataclass(frozen=True)
class Probe:
    ok: bool
    status_code: int | None
    latency_ms: int | None
    error: str | None


def probe(url: str, timeout_seconds: float) -> Probe:
    """Egy HTTP GET explicit timeouttal. Az átirányítást nem követjük: az megkerülné az
    allowlistet (a Location bármilyen belső címre mutathatna)."""
    settings = get_settings()
    try:
        validate_target(url, settings.target_allowlist, system_resolver)
    except TargetNotAllowedError as exc:
        return Probe(False, None, None, f"target not allowed: {exc}")

    started = time.perf_counter()
    try:
        response = httpx.get(
            url,
            timeout=timeout_seconds,
            follow_redirects=False,
            headers={"User-Agent": settings.check_user_agent},
        )
    except httpx.HTTPError as exc:
        return Probe(False, None, None, f"{type(exc).__name__}: {exc}"[:500])
    latency_ms = int((time.perf_counter() - started) * 1000)
    ok = 200 <= response.status_code < 400
    return Probe(ok, response.status_code, latency_ms, None if ok else "unexpected status")


def record_result(
    session: Session, monitor_id: uuid.UUID, scheduled_at: datetime, result: Probe, now: datetime
) -> Action:
    """Egy tranzakcióban: eredmény mentése, állapot léptetése, incidens és kézbesítés.

    A monitor sorát zároljuk (FOR UPDATE), így két párhuzamos eredmény nem léptetheti
    egyszerre az állapotgépet. Az incidensnyitás `ON CONFLICT DO NOTHING` a részleges
    unique indexen: ha mégis lenne már nyitott incidens, nem keletkezik második.
    """
    monitor = session.execute(
        select(Monitor).where(Monitor.id == monitor_id).with_for_update()
    ).scalar_one_or_none()
    if monitor is None:
        return Action.NONE

    session.add(
        CheckResult(
            monitor_id=monitor.id,
            scheduled_at=scheduled_at,
            checked_at=now,
            ok=result.ok,
            status_code=result.status_code,
            latency_ms=result.latency_ms,
            error=result.error,
        )
    )
    transition = evaluate(
        MonitorState(monitor.status, monitor.consecutive_failures),
        result.ok,
        monitor.failure_threshold,
    )
    monitor.status = transition.status
    monitor.consecutive_failures = transition.consecutive_failures

    if transition.action is Action.OPEN_INCIDENT:
        cause = result.error or "check failed"
        if result.status_code is not None:
            cause = f"HTTP {result.status_code}"
        incident_id = session.execute(
            insert(Incident)
            .values(id=uuid.uuid4(), monitor_id=monitor.id, opened_at=now, cause=cause)
            .on_conflict_do_nothing(
                index_elements=[Incident.monitor_id],
                index_where=Incident.resolved_at.is_(None),
            )
            .returning(Incident.id)
        ).scalar_one_or_none()
        if incident_id is not None:
            _queue_delivery(session, monitor, EVENT_OPENED, incident_id, now, None, cause, now)
    elif transition.action is Action.RESOLVE_INCIDENT:
        resolved = session.execute(
            update(Incident)
            .where(Incident.monitor_id == monitor.id, Incident.resolved_at.is_(None))
            .values(resolved_at=now)
            .returning(Incident.id, Incident.opened_at, Incident.cause)
        ).one_or_none()
        if resolved is not None:
            _queue_delivery(
                session,
                monitor,
                EVENT_RESOLVED,
                resolved.id,
                resolved.opened_at,
                now,
                resolved.cause,
                now,
            )
    return transition.action


def _queue_delivery(
    session: Session,
    monitor: Monitor,
    event: str,
    incident_id: uuid.UUID,
    opened_at: datetime,
    resolved_at: datetime | None,
    cause: str,
    now: datetime,
) -> None:
    """A kézbesítés csak DB-sor; a scheduler teszi sorba, amikor esedékes (outbox-minta)."""
    if not monitor.webhook_url:
        return
    session.add(
        WebhookDelivery(
            incident_id=incident_id,
            event=event,
            url=monitor.webhook_url,
            payload=build_payload(
                event=event,
                incident_id=incident_id,
                monitor_id=monitor.id,
                monitor_name=monitor.name,
                monitor_url=monitor.url,
                opened_at=opened_at,
                resolved_at=resolved_at,
                cause=cause,
            ),
            next_attempt_at=now,
        )
    )


def run_check(monitor_id: str, scheduled_at: str) -> None:
    job = get_current_job()
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(job_id=job.id if job else None, monitor_id=monitor_id)
    monitor_uuid = uuid.UUID(monitor_id)
    scheduled = datetime.fromisoformat(scheduled_at)

    # 1. rövid olvasó tranzakció; a hálózati hívás alatt nem tartunk DB-kapcsolatot zárva.
    with session_scope() as session:
        monitor = session.get(Monitor, monitor_uuid)
        if monitor is None or not monitor.enabled:
            log.info("check_skipped", reason="monitor missing or disabled")
            return
        url, timeout = monitor.url, float(monitor.timeout_seconds)

    started_at = datetime.now(UTC)
    metrics.CHECK_LAG.observe(max((started_at - scheduled).total_seconds(), 0.0))
    result = probe(url, timeout)

    # 2. rövid író tranzakció.
    with session_scope() as session:
        action = record_result(session, monitor_uuid, scheduled, result, datetime.now(UTC))

    metrics.CHECKS.labels(result="ok" if result.ok else "fail").inc()
    if result.latency_ms is not None:
        metrics.CHECK_LATENCY.observe(result.latency_ms / 1000)
    log.info(
        "check_completed",
        ok=result.ok,
        status_code=result.status_code,
        latency_ms=result.latency_ms,
        error=result.error,
        action=action.value,
    )
