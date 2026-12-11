"""Integrációs tesztek: valódi PostgreSQL és Redis testcontainers-szel."""

import os
import uuid
from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.redis import RedisContainer

from orszem.cli import hash_key
from orszem.core import db, queue
from orszem.core.config import get_settings
from orszem.core.models import ApiKey, Monitor

API_KEY = "integration-test-key"
OTHER_API_KEY = "another-tenant-key"
TABLES = "webhook_deliveries, incidents, check_results, monitors, api_keys"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "/integration/" in str(item.fspath):
            item.add_marker(pytest.mark.integration)


def alembic_config() -> Config:
    return Config(os.path.join(os.path.dirname(__file__), "..", "..", "alembic.ini"))


@pytest.fixture(scope="session")
def infrastructure() -> Iterator[None]:
    with (
        PostgresContainer(
            "postgres:16-alpine", username="orszem", password="test", dbname="orszem"
        ) as pg,
        RedisContainer("redis:7-alpine") as redis,
    ):
        os.environ.update(
            {
                "DATABASE_HOST": pg.get_container_host_ip(),
                "DATABASE_PORT": str(pg.get_exposed_port(5432)),
                "DATABASE_NAME": "orszem",
                "DATABASE_USER": "orszem",
                "DATABASE_PASSWORD": "test",
                "REDIS_URL": f"redis://{redis.get_container_host_ip()}:{redis.get_exposed_port(6379)}/0",
                "MIN_INTERVAL_SECONDS": "1",
                "TARGET_ALLOWLIST": r"^(demo-target|webhook-sink)$",
                "WEBHOOK_MAX_ATTEMPTS": "3",
                "WEBHOOK_BACKOFF_BASE_SECONDS": "2",
            }
        )
        get_settings.cache_clear()
        db.reset_caches()
        queue.reset_caches()
        command.upgrade(alembic_config(), "head")
        yield
        db.reset_caches()


@pytest.fixture(autouse=True)
def clean_state(infrastructure: None) -> Iterator[None]:
    with db.get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))
    queue.get_redis().flushdb()
    yield


@pytest.fixture
def session() -> Iterator[Session]:
    with db.get_sessionmaker()() as session:
        yield session


@pytest.fixture
def api_key(session: Session) -> ApiKey:
    key = ApiKey(name="test", key_hash=hash_key(API_KEY))
    session.add(key)
    session.commit()
    return key


@pytest.fixture
def other_api_key(session: Session) -> ApiKey:
    key = ApiKey(name="other", key_hash=hash_key(OTHER_API_KEY))
    session.add(key)
    session.commit()
    return key


@pytest.fixture
def make_monitor(session: Session, api_key: ApiKey):  # type: ignore[no-untyped-def]
    def _make(**overrides: object) -> Monitor:
        values: dict[str, object] = {
            "id": uuid.uuid4(),
            "owner_key_id": api_key.id,
            "name": "demo",
            "url": "http://demo-target:8000/",
            "interval_seconds": 30,
            "failure_threshold": 3,
            "webhook_url": "http://webhook-sink:8000/hooks",
        }
        values.update(overrides)
        monitor = Monitor(**values)
        session.add(monitor)
        session.commit()
        return monitor

    return _make


@pytest.fixture
def client(infrastructure: None) -> Iterator[TestClient]:
    from orszem.api.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture
def auth() -> dict[str, str]:
    return {"X-API-Key": API_KEY}
