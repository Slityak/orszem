"""Kérés- és válaszsémák (pydantic)."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class MonitorCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    url: str = Field(min_length=1, max_length=2048)
    interval_seconds: int = Field(ge=1, le=86400)
    timeout_seconds: int = Field(default=5, ge=1, le=30)
    failure_threshold: int = Field(default=3, ge=1, le=20)
    webhook_url: str | None = Field(default=None, max_length=2048)
    enabled: bool = True


class MonitorUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    url: str | None = Field(default=None, min_length=1, max_length=2048)
    interval_seconds: int | None = Field(default=None, ge=1, le=86400)
    timeout_seconds: int | None = Field(default=None, ge=1, le=30)
    failure_threshold: int | None = Field(default=None, ge=1, le=20)
    webhook_url: str | None = Field(default=None, max_length=2048)
    enabled: bool | None = None


class CheckOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    scheduled_at: datetime
    checked_at: datetime
    ok: bool
    status_code: int | None
    latency_ms: int | None
    error: str | None


class MonitorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    url: str
    interval_seconds: int
    timeout_seconds: int
    failure_threshold: int
    webhook_url: str | None
    enabled: bool
    status: str
    consecutive_failures: int
    next_check_at: datetime
    created_at: datetime
    updated_at: datetime


class MonitorDetail(MonitorOut):
    uptime_24h_percent: float | None
    last_check: CheckOut | None


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    monitor_id: uuid.UUID
    opened_at: datetime
    resolved_at: datetime | None
    cause: str


class DeliveryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_id: uuid.UUID
    event: str
    url: str
    payload: dict[str, Any]
    status: str
    attempts: int
    last_error: str | None
    next_attempt_at: datetime
    created_at: datetime
    updated_at: datetime
