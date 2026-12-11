"""Incidensek és webhook-kézbesítések (köztük a dead letterek kézi újraküldése)."""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select

from orszem.api.deps import ApiKeyDep, SessionDep
from orszem.api.schemas import DeliveryOut, IncidentOut
from orszem.core.logging import get_logger
from orszem.core.models import Incident, Monitor, WebhookDelivery
from orszem.domain.backoff import DELIVERY_FAILED, DELIVERY_PENDING

router = APIRouter(tags=["incidents"])
log = get_logger(__name__)


@router.get("/incidents")
def list_incidents(
    session: SessionDep,
    api_key: ApiKeyDep,
    open: Annotated[bool | None, Query()] = None,
) -> list[IncidentOut]:
    query = (
        select(Incident)
        .join(Monitor, Monitor.id == Incident.monitor_id)
        .where(Monitor.owner_key_id == api_key.id)
        .order_by(Incident.opened_at.desc())
        .limit(500)
    )
    if open is True:
        query = query.where(Incident.resolved_at.is_(None))
    elif open is False:
        query = query.where(Incident.resolved_at.is_not(None))
    return [IncidentOut.model_validate(row) for row in session.execute(query).scalars()]


@router.get("/deliveries")
def list_deliveries(
    session: SessionDep,
    api_key: ApiKeyDep,
    status_filter: Annotated[
        Literal["pending", "succeeded", "failed"] | None, Query(alias="status")
    ] = None,
) -> list[DeliveryOut]:
    query = (
        select(WebhookDelivery)
        .join(Incident, Incident.id == WebhookDelivery.incident_id)
        .join(Monitor, Monitor.id == Incident.monitor_id)
        .where(Monitor.owner_key_id == api_key.id)
        .order_by(WebhookDelivery.created_at.desc())
        .limit(500)
    )
    if status_filter is not None:
        query = query.where(WebhookDelivery.status == status_filter)
    return [DeliveryOut.model_validate(row) for row in session.execute(query).scalars()]


@router.post("/deliveries/{delivery_id}/retry")
def retry_delivery(delivery_id: uuid.UUID, session: SessionDep, api_key: ApiKeyDep) -> DeliveryOut:
    """Helyreállítási útvonal: egy `failed` kézbesítés visszakerül `pending`-be, nulláról
    induló kísérletszámmal; innen a scheduler veszi fel, mint bármely esedékes kézbesítést."""
    delivery = session.execute(
        select(WebhookDelivery)
        .join(Incident, Incident.id == WebhookDelivery.incident_id)
        .join(Monitor, Monitor.id == Incident.monitor_id)
        .where(WebhookDelivery.id == delivery_id, Monitor.owner_key_id == api_key.id)
        .with_for_update(of=WebhookDelivery)
    ).scalar_one_or_none()
    if delivery is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="delivery not found")
    if delivery.status != DELIVERY_FAILED:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"only failed deliveries can be retried (current status: {delivery.status})",
        )
    delivery.status = DELIVERY_PENDING
    delivery.attempts = 0
    delivery.next_attempt_at = datetime.now(UTC)
    session.commit()
    session.refresh(delivery)
    log.info("delivery_retry_requested", delivery_id=str(delivery.id))
    return DeliveryOut.model_validate(delivery)
