import uuid
from datetime import UTC, datetime

import pytest

from orszem.domain.webhooks import EVENT_OPENED, EVENT_RESOLVED, build_payload

INCIDENT = uuid.UUID("11111111-1111-1111-1111-111111111111")
MONITOR = uuid.UUID("22222222-2222-2222-2222-222222222222")
OPENED = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
RESOLVED = datetime(2026, 12, 9, 12, 5, tzinfo=UTC)


def payload(event: str, resolved_at: datetime | None) -> dict[str, object]:
    return build_payload(
        event=event,
        incident_id=INCIDENT,
        monitor_id=MONITOR,
        monitor_name="shop",
        monitor_url="http://demo-target:8000/",
        opened_at=OPENED,
        resolved_at=resolved_at,
        cause="HTTP 503",
    )


def test_opened_payload_shape() -> None:
    assert payload(EVENT_OPENED, None) == {
        "event": "incident.opened",
        "incident_id": str(INCIDENT),
        "monitor": {"id": str(MONITOR), "name": "shop", "url": "http://demo-target:8000/"},
        "opened_at": "2026-12-09T12:00:00+00:00",
        "resolved_at": None,
        "cause": "HTTP 503",
    }


def test_resolved_payload_carries_both_timestamps() -> None:
    body = payload(EVENT_RESOLVED, RESOLVED)
    assert body["event"] == "incident.resolved"
    assert body["opened_at"] == "2026-12-09T12:00:00+00:00"
    assert body["resolved_at"] == "2026-12-09T12:05:00+00:00"


def test_unknown_event_rejected() -> None:
    with pytest.raises(ValueError, match="ismeretlen"):
        payload("incident.exploded", None)
