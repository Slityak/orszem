"""A webhook-üzenet felépítése."""

from datetime import datetime
from typing import Any
from uuid import UUID

EVENT_OPENED = "incident.opened"
EVENT_RESOLVED = "incident.resolved"
EVENT_HEADER = "X-Orszem-Event"


def build_payload(
    *,
    event: str,
    incident_id: UUID,
    monitor_id: UUID,
    monitor_name: str,
    monitor_url: str,
    opened_at: datetime,
    resolved_at: datetime | None,
    cause: str,
) -> dict[str, Any]:
    if event not in (EVENT_OPENED, EVENT_RESOLVED):
        raise ValueError(f"ismeretlen esemény: {event}")
    return {
        "event": event,
        "incident_id": str(incident_id),
        "monitor": {"id": str(monitor_id), "name": monitor_name, "url": monitor_url},
        "opened_at": opened_at.isoformat(),
        "resolved_at": resolved_at.isoformat() if resolved_at else None,
        "cause": cause,
    }
