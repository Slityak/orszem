"""Monitorok kezelése."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import Integer, func, select
from sqlalchemy.orm import Session

from orszem.api.deps import ApiKeyDep, SessionDep
from orszem.api.schemas import (
    CheckOut,
    IncidentOut,
    MonitorCreate,
    MonitorDetail,
    MonitorOut,
    MonitorUpdate,
)
from orszem.core.config import get_settings
from orszem.core.models import ApiKey, CheckResult, Incident, Monitor
from orszem.domain.allowlist import TargetNotAllowedError, system_resolver, validate_target

router = APIRouter(prefix="/monitors", tags=["monitors"])


def _validate_urls(url: str | None, webhook_url: str | None) -> None:
    allowlist = get_settings().target_allowlist
    for field, value in (("url", url), ("webhook_url", webhook_url)):
        if value is None:
            continue
        try:
            validate_target(value, allowlist, system_resolver)
        except TargetNotAllowedError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=f"{field}: {exc}") from exc


def _validate_interval(interval_seconds: int | None) -> None:
    minimum = get_settings().min_interval_seconds
    if interval_seconds is not None and interval_seconds < minimum:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"interval_seconds must be at least {minimum}",
        )


def get_owned_monitor(session: Session, api_key: ApiKey, monitor_id: uuid.UUID) -> Monitor:
    """Más kulcs monitorja 404, nem 403: a létezését sem áruljuk el."""
    monitor = session.execute(
        select(Monitor).where(Monitor.id == monitor_id, Monitor.owner_key_id == api_key.id)
    ).scalar_one_or_none()
    if monitor is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="monitor not found")
    return monitor


@router.post("", status_code=status.HTTP_201_CREATED)
def create_monitor(body: MonitorCreate, session: SessionDep, api_key: ApiKeyDep) -> MonitorOut:
    _validate_interval(body.interval_seconds)
    _validate_urls(body.url, body.webhook_url)
    monitor = Monitor(owner_key_id=api_key.id, **body.model_dump())
    session.add(monitor)
    session.commit()
    session.refresh(monitor)
    return MonitorOut.model_validate(monitor)


@router.get("")
def list_monitors(session: SessionDep, api_key: ApiKeyDep) -> list[MonitorOut]:
    monitors = session.execute(
        select(Monitor).where(Monitor.owner_key_id == api_key.id).order_by(Monitor.created_at)
    ).scalars()
    return [MonitorOut.model_validate(monitor) for monitor in monitors]


@router.get("/{monitor_id}")
def get_monitor(monitor_id: uuid.UUID, session: SessionDep, api_key: ApiKeyDep) -> MonitorDetail:
    monitor = get_owned_monitor(session, api_key, monitor_id)
    since = datetime.now(UTC) - timedelta(hours=24)
    total, ok_count = session.execute(
        select(func.count(), func.coalesce(func.sum(CheckResult.ok.cast(Integer)), 0)).where(
            CheckResult.monitor_id == monitor.id, CheckResult.checked_at >= since
        )
    ).one()
    last_check = session.execute(
        select(CheckResult)
        .where(CheckResult.monitor_id == monitor.id)
        .order_by(CheckResult.checked_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    return MonitorDetail(
        **MonitorOut.model_validate(monitor).model_dump(),
        uptime_24h_percent=round(100 * ok_count / total, 3) if total else None,
        last_check=CheckOut.model_validate(last_check) if last_check else None,
    )


@router.patch("/{monitor_id}")
def update_monitor(
    monitor_id: uuid.UUID, body: MonitorUpdate, session: SessionDep, api_key: ApiKeyDep
) -> MonitorOut:
    monitor = get_owned_monitor(session, api_key, monitor_id)
    changes = body.model_dump(exclude_unset=True)
    _validate_interval(changes.get("interval_seconds"))
    _validate_urls(changes.get("url"), changes.get("webhook_url"))
    for field, value in changes.items():
        if value is None and field != "webhook_url":
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"{field} must not be null"
            )
        setattr(monitor, field, value)
    session.commit()
    session.refresh(monitor)
    return MonitorOut.model_validate(monitor)


@router.delete("/{monitor_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_monitor(monitor_id: uuid.UUID, session: SessionDep, api_key: ApiKeyDep) -> None:
    session.delete(get_owned_monitor(session, api_key, monitor_id))
    session.commit()


@router.get("/{monitor_id}/checks")
def list_checks(
    monitor_id: uuid.UUID,
    session: SessionDep,
    api_key: ApiKeyDep,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> list[CheckOut]:
    monitor = get_owned_monitor(session, api_key, monitor_id)
    checks = session.execute(
        select(CheckResult)
        .where(CheckResult.monitor_id == monitor.id)
        .order_by(CheckResult.checked_at.desc())
        .limit(limit)
    ).scalars()
    return [CheckOut.model_validate(check) for check in checks]


@router.get("/{monitor_id}/incidents")
def list_monitor_incidents(
    monitor_id: uuid.UUID, session: SessionDep, api_key: ApiKeyDep
) -> list[IncidentOut]:
    monitor = get_owned_monitor(session, api_key, monitor_id)
    incidents = session.execute(
        select(Incident)
        .where(Incident.monitor_id == monitor.id)
        .order_by(Incident.opened_at.desc())
    ).scalars()
    return [IncidentOut.model_validate(incident) for incident in incidents]
