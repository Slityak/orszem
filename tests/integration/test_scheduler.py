import threading
from datetime import UTC, datetime, timedelta

import pytest
from rq import SimpleWorker
from sqlalchemy import select
from sqlalchemy.orm import Session

from orszem import scheduler
from orszem.core import db, queue
from orszem.core.models import CheckResult, Monitor, WebhookDelivery
from orszem.jobs import checks, webhooks


def test_uncommitted_claim_hides_rows_from_second_scheduler(make_monitor) -> None:  # type: ignore[no-untyped-def]
    ids = {make_monitor(name=f"m{i}").id for i in range(6)}
    now = datetime.now(UTC) + timedelta(seconds=1)
    first, second = db.get_sessionmaker()(), db.get_sessionmaker()()
    try:
        claimed_first = scheduler.claim_due_checks(first, now, limit=4)
        # Az első tranzakció még nyitva van: a második nem vár rá, hanem átugorja a zárolt sorokat.
        claimed_second = scheduler.claim_due_checks(second, now, limit=10)
        first.commit()
        second.commit()
    finally:
        first.close()
        second.close()

    first_ids = {c.monitor_id for c in claimed_first}
    second_ids = {c.monitor_id for c in claimed_second}
    assert len(first_ids) == 4
    assert first_ids.isdisjoint(second_ids)
    assert first_ids | second_ids == ids


def test_parallel_ticks_never_schedule_a_monitor_twice(make_monitor) -> None:  # type: ignore[no-untyped-def]
    ids = {make_monitor(name=f"m{i}").id for i in range(40)}
    now = datetime.now(UTC) + timedelta(seconds=1)
    barrier = threading.Barrier(4)
    results: list[list[scheduler.DueCheck]] = []
    lock = threading.Lock()

    def one_scheduler() -> None:
        with db.get_sessionmaker()() as session:
            barrier.wait(timeout=5)
            claimed = scheduler.claim_due_checks(session, now, limit=40)
            session.commit()
        with lock:
            results.append(claimed)

    threads = [threading.Thread(target=one_scheduler) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    claimed_ids = [check.monitor_id for claimed in results for check in claimed]
    assert len(claimed_ids) == len(set(claimed_ids)) == 40
    assert set(claimed_ids) == ids


def test_claim_leases_monitor_for_one_interval(make_monitor, session: Session) -> None:  # type: ignore[no-untyped-def]
    monitor = make_monitor(interval_seconds=30)
    now = datetime.now(UTC) + timedelta(seconds=1)
    assert len(scheduler.claim_due_checks(session, now, 10)) == 1
    session.commit()
    assert scheduler.claim_due_checks(session, now, 10) == []
    session.commit()
    # Ha a sorba tett feladat elveszne, egy intervallum múlva a monitor újra esedékes.
    later = now + timedelta(seconds=31)
    again = scheduler.claim_due_checks(session, later, 10)
    assert [c.monitor_id for c in again] == [monitor.id]


def test_disabled_monitors_are_not_scheduled(make_monitor, session: Session) -> None:  # type: ignore[no-untyped-def]
    make_monitor(enabled=False)
    assert scheduler.claim_due_checks(session, datetime.now(UTC) + timedelta(hours=1), 10) == []


def test_tick_enqueues_and_worker_runs_the_whole_outage_pipeline(
    make_monitor,  # type: ignore[no-untyped-def]
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Scheduler → Redis → worker → DB, valódi RQ-val; csak a kimenő HTTP van helyettesítve."""
    monitor = make_monitor(failure_threshold=1, interval_seconds=1)
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(
        checks, "probe", lambda url, timeout: checks.Probe(False, 503, 12, "unexpected status")
    )
    monkeypatch.setattr(webhooks, "send", lambda url, event, payload: sent.append((url, event)))

    def work() -> None:
        SimpleWorker(
            [queue.get_queue(name) for name in queue.QUEUE_NAMES], connection=queue.get_redis()
        ).work(burst=True)

    assert scheduler.tick() == (1, 0)
    assert queue.get_queue(queue.CHECKS_QUEUE).count == 1
    work()
    assert session.execute(select(CheckResult.ok)).scalars().all() == [False]

    assert scheduler.tick() == (0, 1)  # a kézbesítést is a scheduler teszi sorba
    work()
    session.expire_all()
    delivery = session.execute(select(WebhookDelivery)).scalar_one()
    assert delivery.status == "succeeded"
    assert sent == [("http://webhook-sink:8000/hooks", "incident.opened")]
    assert session.get(Monitor, monitor.id).status == "down"  # type: ignore[union-attr]
