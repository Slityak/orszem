import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from orszem import scheduler
from orszem.core.models import Incident, Monitor, WebhookDelivery
from orszem.domain.incidents import Action
from orszem.jobs import webhooks
from orszem.jobs.checks import Probe, record_result

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
FAIL = Probe(False, 503, 10, "unexpected status")
OK = Probe(True, 200, 10, None)


def count(session: Session, model: type) -> int:
    return int(session.execute(select(func.count()).select_from(model)).scalar_one())


def test_database_refuses_second_open_incident(make_monitor, session: Session) -> None:  # type: ignore[no-untyped-def]
    monitor = make_monitor()
    session.add(Incident(monitor_id=monitor.id, opened_at=NOW, cause="a"))
    session.commit()
    session.add(Incident(monitor_id=monitor.id, opened_at=NOW, cause="b"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    # Lezárt incidensből viszont akárhány lehet.
    session.add(Incident(monitor_id=monitor.id, opened_at=NOW, resolved_at=NOW, cause="c"))
    session.commit()
    assert count(session, Incident) == 2


def test_outage_opens_one_incident_and_recovery_resolves_it(make_monitor, session: Session) -> None:  # type: ignore[no-untyped-def]
    monitor = make_monitor(failure_threshold=3)
    actions = []
    for i, result in enumerate([FAIL, FAIL, FAIL, FAIL, OK]):
        actions.append(record_result(session, monitor.id, NOW, result, NOW + timedelta(seconds=i)))
        session.commit()

    assert actions == [
        Action.NONE,
        Action.NONE,
        Action.OPEN_INCIDENT,
        Action.NONE,
        Action.RESOLVE_INCIDENT,
    ]
    incident = session.execute(select(Incident)).scalar_one()
    assert incident.cause == "HTTP 503"
    assert incident.resolved_at == NOW + timedelta(seconds=4)
    events = session.execute(
        select(WebhookDelivery.event).order_by(WebhookDelivery.created_at)
    ).scalars()
    assert sorted(events) == ["incident.opened", "incident.resolved"]
    session.refresh(monitor)
    assert (monitor.status, monitor.consecutive_failures) == ("up", 0)


def test_opening_is_idempotent_even_if_state_machine_is_replayed(
    make_monitor,  # type: ignore[no-untyped-def]
    session: Session,
) -> None:
    monitor = make_monitor(failure_threshold=1)
    record_result(session, monitor.id, NOW, FAIL, NOW)
    session.commit()
    # Szimulált anomália: az állapot visszaíródik, mintha nem lenne nyitott incidens.
    monitor.status, monitor.consecutive_failures = "up", 0
    session.commit()
    record_result(session, monitor.id, NOW, FAIL, NOW)
    session.commit()
    assert count(session, Incident) == 1
    assert count(session, WebhookDelivery) == 1


def test_monitor_without_webhook_gets_incident_but_no_delivery(
    make_monitor, session: Session
) -> None:  # type: ignore[no-untyped-def]
    monitor = make_monitor(failure_threshold=1, webhook_url=None)
    record_result(session, monitor.id, NOW, FAIL, NOW)
    session.commit()
    assert count(session, Incident) == 1
    assert count(session, WebhookDelivery) == 0


def test_result_for_deleted_monitor_is_ignored(session: Session, api_key: object) -> None:
    assert record_result(session, uuid.uuid4(), NOW, FAIL, NOW) is Action.NONE


def _delivery(make_monitor, session: Session) -> WebhookDelivery:  # type: ignore[no-untyped-def]
    monitor = make_monitor(failure_threshold=1)
    record_result(session, monitor.id, NOW, FAIL, NOW)
    session.commit()
    return session.execute(select(WebhookDelivery)).scalar_one()


def test_failed_attempts_back_off_then_dead_letter(make_monitor, session: Session) -> None:  # type: ignore[no-untyped-def]
    delivery = _delivery(make_monitor, session)
    # A tesztkörnyezetben WEBHOOK_MAX_ATTEMPTS=3, base=2 s.
    assert webhooks.record_attempt(session, delivery.id, "HTTP 500", NOW) == "pending"
    session.commit()
    session.refresh(delivery)
    assert (delivery.attempts, delivery.next_attempt_at) == (1, NOW + timedelta(seconds=4))

    assert webhooks.record_attempt(session, delivery.id, "HTTP 500", NOW) == "pending"
    session.commit()
    session.refresh(delivery)
    assert (delivery.attempts, delivery.next_attempt_at) == (2, NOW + timedelta(seconds=8))

    assert webhooks.record_attempt(session, delivery.id, "HTTP 500", NOW) == "failed"
    session.commit()
    session.refresh(delivery)
    assert (delivery.status, delivery.attempts, delivery.last_error) == ("failed", 3, "HTTP 500")
    # Dead letter: több kísérlet nem történik, és a scheduler sem veszi fel.
    assert webhooks.record_attempt(session, delivery.id, None, NOW) is None
    assert scheduler.claim_due_deliveries(session, NOW + timedelta(days=1), 10, 30) == []


def test_successful_attempt_marks_delivery_succeeded(make_monitor, session: Session) -> None:  # type: ignore[no-untyped-def]
    delivery = _delivery(make_monitor, session)
    assert webhooks.record_attempt(session, delivery.id, None, NOW) == "succeeded"
    session.commit()
    session.refresh(delivery)
    assert (delivery.status, delivery.attempts, delivery.last_error) == ("succeeded", 1, None)


def test_claimed_delivery_is_leased_and_reappears_after_lease(
    make_monitor, session: Session
) -> None:  # type: ignore[no-untyped-def]
    delivery = _delivery(make_monitor, session)
    assert scheduler.claim_due_deliveries(session, NOW, 10, lease=30) == [delivery.id]
    session.commit()
    assert scheduler.claim_due_deliveries(session, NOW + timedelta(seconds=5), 10, 30) == []
    # Ha a worker a kísérlet közben meghal, a bérlet lejárta után újra sorba kerül.
    assert scheduler.claim_due_deliveries(session, NOW + timedelta(seconds=31), 10, 30) == [
        delivery.id
    ]


def test_deliver_webhook_job_records_outcome(
    make_monitor,  # type: ignore[no-untyped-def]
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    delivery = _delivery(make_monitor, session)
    monkeypatch.setattr(webhooks, "send", lambda url, event, payload: "HTTP 500")
    webhooks.deliver_webhook(str(delivery.id))
    session.refresh(delivery)
    assert (delivery.status, delivery.attempts) == ("pending", 1)

    monkeypatch.setattr(webhooks, "send", lambda url, event, payload: None)
    webhooks.deliver_webhook(str(delivery.id))
    session.refresh(delivery)
    assert delivery.status == "succeeded"
    assert session.get(Monitor, uuid.UUID(delivery.payload["monitor"]["id"])) is not None
