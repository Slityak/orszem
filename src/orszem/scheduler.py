"""Scheduler: a lejárt monitorokat és kézbesítéseket a DB-ből választja ki és sorba teszi.

A DB az igazság forrása (ADR-0003). A kiválasztás `FOR UPDATE SKIP LOCKED`, és ugyanabban
a tranzakcióban előre is toljuk a következő esedékességet ("lease"). Ha a sorba tett
feladat elvész (Redis vagy worker hiba), a sor a lease lejártakor újra esedékes lesz:
legfeljebb egy intervallumnyi késés keletkezik, adatvesztés nem.
"""

import signal
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import FrameType

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from orszem.core import metrics
from orszem.core.config import get_settings
from orszem.core.db import session_scope
from orszem.core.logging import configure_logging, get_logger
from orszem.core.models import Incident, Monitor, WebhookDelivery
from orszem.core.ops_server import Heartbeat, start_ops_server
from orszem.core.queue import CHECKS_QUEUE, QUEUE_NAMES, WEBHOOKS_QUEUE, get_queue
from orszem.domain.backoff import DELIVERY_PENDING

log = get_logger(__name__)


@dataclass(frozen=True)
class DueCheck:
    monitor_id: uuid.UUID
    scheduled_at: datetime


def claim_due_checks(session: Session, now: datetime, limit: int) -> list[DueCheck]:
    """Kiválasztja és "lefoglalja" az esedékes monitorokat a hívó tranzakciójában."""
    monitors = session.execute(
        select(Monitor)
        .where(Monitor.enabled.is_(True), Monitor.next_check_at <= now)
        .order_by(Monitor.next_check_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).scalars()
    due: list[DueCheck] = []
    for monitor in monitors:
        due.append(DueCheck(monitor.id, monitor.next_check_at))
        # Nem a régi esedékességhez, hanem a mostani időhöz adjuk az intervallumot:
        # leállás után így nem zúdul rá a célra az összes elmaradt ellenőrzés.
        monitor.next_check_at = now + timedelta(seconds=monitor.interval_seconds)
    return due


def claim_due_deliveries(
    session: Session, now: datetime, limit: int, lease: float
) -> list[uuid.UUID]:
    deliveries = session.execute(
        select(WebhookDelivery)
        .where(WebhookDelivery.status == DELIVERY_PENDING, WebhookDelivery.next_attempt_at <= now)
        .order_by(WebhookDelivery.next_attempt_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).scalars()
    claimed: list[uuid.UUID] = []
    for delivery in deliveries:
        claimed.append(delivery.id)
        delivery.next_attempt_at = now + timedelta(seconds=lease)
    return claimed


def tick() -> tuple[int, int]:
    """Egy ütemezési kör. A sorba tétel a commit UTÁN történik, hogy a worker már lássa
    a módosított sort; ha a kettő között hal meg a folyamat, a lease véd."""
    settings = get_settings()
    now = datetime.now(UTC)
    with session_scope() as session:
        checks = claim_due_checks(session, now, settings.scheduler_batch_size)
        deliveries = claim_due_deliveries(
            session, now, settings.scheduler_batch_size, settings.webhook_lease_seconds
        )
        open_incidents = session.execute(
            select(func.count()).select_from(Incident).where(Incident.resolved_at.is_(None))
        ).scalar_one()

    checks_queue, webhooks_queue = get_queue(CHECKS_QUEUE), get_queue(WEBHOOKS_QUEUE)
    for check in checks:
        checks_queue.enqueue(
            "orszem.jobs.checks.run_check",
            str(check.monitor_id),
            check.scheduled_at.isoformat(),
            result_ttl=0,
            failure_ttl=3600,
        )
    for delivery_id in deliveries:
        webhooks_queue.enqueue(
            "orszem.jobs.webhooks.deliver_webhook", str(delivery_id), result_ttl=0, failure_ttl=3600
        )

    metrics.INCIDENTS_OPEN.set(open_incidents)
    for name in QUEUE_NAMES:
        metrics.QUEUE_DEPTH.labels(queue=name).set(get_queue(name).count)
    return len(checks), len(deliveries)


class _Stop:
    requested = False

    def __call__(self, _signum: int, _frame: FrameType | None) -> None:
        self.requested = True


def main() -> None:
    settings = get_settings()
    configure_logging("scheduler", settings.log_level)
    heartbeat = Heartbeat(settings.heartbeat_max_age_seconds)
    start_ops_server(settings.ops_port, heartbeat)
    stop = _Stop()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    log.info("scheduler_started", tick_seconds=settings.scheduler_tick_seconds)

    while not stop.requested:
        started = time.monotonic()
        try:
            checks, deliveries = tick()
            heartbeat.beat()
            if checks or deliveries:
                log.debug("tick", checks=checks, deliveries=deliveries)
        except Exception:
            # A DB vagy a Redis átmeneti kiesése nem állíthatja le a schedulert; a hibát
            # naplózzuk, és a következő körben újrapróbáljuk. Tartós hiba esetén a
            # szívverés elmarad, és a liveness probe újraindítja a podot.
            log.exception("tick_failed")
        time.sleep(max(settings.scheduler_tick_seconds - (time.monotonic() - started), 0.0))
    log.info("scheduler_stopped")


if __name__ == "__main__":
    main()
