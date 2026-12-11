import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from orszem import cli
from orszem.core import db, queue
from orszem.core.models import ApiKey, CheckResult, Incident, Monitor, WebhookDelivery
from tests.integration.conftest import OTHER_API_KEY

BODY = {
    "name": "demo",
    "url": "http://demo-target:8000/",
    "interval_seconds": 5,
    "webhook_url": "http://webhook-sink:8000/hooks",
}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/monitors"),
        ("POST", "/monitors"),
        ("GET", f"/monitors/{uuid.uuid4()}"),
        ("GET", "/incidents"),
        ("GET", "/deliveries"),
        ("POST", f"/deliveries/{uuid.uuid4()}/retry"),
    ],
)
def test_requests_without_api_key_are_rejected(client: TestClient, method: str, path: str) -> None:
    response = client.request(method, path)
    assert response.status_code == 401
    assert response.json() == {"detail": "missing or invalid API key"}


def test_wrong_api_key_is_rejected(client: TestClient, api_key: ApiKey) -> None:
    assert client.get("/monitors", headers={"X-API-Key": "wrong"}).status_code == 401


def test_health_and_metrics_need_no_key(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").json() == {"database": "ok", "redis": "ok"}
    assert client.get("/metrics").status_code == 200


def test_readyz_is_503_when_database_is_down(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    dead = create_engine(
        "postgresql+psycopg://orszem:x@127.0.0.1:1/orszem", connect_args={"connect_timeout": 1}
    )
    monkeypatch.setattr(db, "get_engine", lambda: dead)
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"database": "unavailable", "redis": "ok"}
    assert client.get("/healthz").status_code == 200  # a liveness ettől független


def test_readyz_is_503_when_redis_is_down(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom() -> None:
        raise ConnectionError("redis is gone")

    monkeypatch.setattr(queue, "ping_redis", boom)
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["redis"] == "unavailable"


def test_monitor_crud(client: TestClient, api_key: ApiKey, auth: dict[str, str]) -> None:
    created = client.post("/monitors", json=BODY, headers=auth)
    assert created.status_code == 201
    monitor = created.json()
    assert monitor["status"] == "unknown"
    assert monitor["failure_threshold"] == 3

    assert [m["id"] for m in client.get("/monitors", headers=auth).json()] == [monitor["id"]]

    detail = client.get(f"/monitors/{monitor['id']}", headers=auth).json()
    assert detail["uptime_24h_percent"] is None
    assert detail["last_check"] is None

    patched = client.patch(
        f"/monitors/{monitor['id']}", json={"enabled": False, "webhook_url": None}, headers=auth
    )
    assert patched.status_code == 200
    assert patched.json()["enabled"] is False
    assert patched.json()["webhook_url"] is None

    assert client.delete(f"/monitors/{monitor['id']}", headers=auth).status_code == 204
    assert client.get(f"/monitors/{monitor['id']}", headers=auth).status_code == 404


@pytest.mark.parametrize(
    ("change", "status", "fragment"),
    [
        ({"url": "http://10.0.0.1/"}, 400, "allowlist"),
        ({"url": "ftp://demo-target/"}, 400, "séma"),
        ({"webhook_url": "http://169.254.169.254/"}, 400, "webhook_url"),
        ({"interval_seconds": 0}, 422, ""),
        ({"name": ""}, 422, ""),
    ],
)
def test_invalid_monitor_is_rejected(
    client: TestClient,
    api_key: ApiKey,
    auth: dict[str, str],
    change: dict[str, object],
    status: int,
    fragment: str,
) -> None:
    response = client.post("/monitors", json={**BODY, **change}, headers=auth)
    assert response.status_code == status
    assert fragment in str(response.json()["detail"])


def test_interval_below_configured_minimum_is_rejected(
    client: TestClient, api_key: ApiKey, auth: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from orszem.core.config import get_settings

    monkeypatch.setattr(get_settings(), "min_interval_seconds", 10)
    response = client.post("/monitors", json=BODY, headers=auth)
    assert response.status_code == 422
    assert response.json() == {"detail": "interval_seconds must be at least 10"}


def test_patch_validates_and_rejects_unknown_fields(
    client: TestClient, auth: dict[str, str], make_monitor
) -> None:  # type: ignore[no-untyped-def]
    monitor = make_monitor()
    url = f"/monitors/{monitor.id}"
    assert client.patch(url, json={"url": "http://127.0.0.1/"}, headers=auth).status_code == 400
    assert client.patch(url, json={"status": "up"}, headers=auth).status_code == 422
    assert client.patch(url, json={"name": None}, headers=auth).status_code == 422


def test_other_tenants_monitor_is_invisible(
    client: TestClient, make_monitor, other_api_key: ApiKey
) -> None:  # type: ignore[no-untyped-def]
    monitor = make_monitor()
    other = {"X-API-Key": OTHER_API_KEY}
    assert client.get("/monitors", headers=other).json() == []
    assert client.get(f"/monitors/{monitor.id}", headers=other).status_code == 404
    assert client.delete(f"/monitors/{monitor.id}", headers=other).status_code == 404


def test_detail_reports_uptime_and_last_check(
    client: TestClient, auth: dict[str, str], make_monitor, session: Session
) -> None:  # type: ignore[no-untyped-def]
    monitor = make_monitor()
    now = datetime.now(UTC)
    for i, ok in enumerate([True, True, True, False]):
        at = now - timedelta(minutes=10 - i)
        session.add(
            CheckResult(
                monitor_id=monitor.id,
                scheduled_at=at,
                checked_at=at,
                ok=ok,
                status_code=200 if ok else 503,
                latency_ms=5,
            )
        )
    old = now - timedelta(hours=30)  # a 24 órás ablakon kívül esik
    session.add(CheckResult(monitor_id=monitor.id, scheduled_at=old, checked_at=old, ok=False))
    session.commit()

    detail = client.get(f"/monitors/{monitor.id}", headers=auth).json()
    assert detail["uptime_24h_percent"] == 75.0
    assert detail["last_check"]["status_code"] == 503

    checks = client.get(f"/monitors/{monitor.id}/checks?limit=2", headers=auth).json()
    assert [c["ok"] for c in checks] == [False, True]
    assert client.get(f"/monitors/{monitor.id}/checks?limit=0", headers=auth).status_code == 422


def _incident_with_delivery(session: Session, monitor: Monitor, status: str) -> WebhookDelivery:
    incident = Incident(monitor_id=monitor.id, opened_at=datetime.now(UTC), cause="HTTP 503")
    session.add(incident)
    session.flush()
    delivery = WebhookDelivery(
        incident_id=incident.id,
        event="incident.opened",
        url="http://webhook-sink:8000/hooks",
        payload={"event": "incident.opened"},
        status=status,
        attempts=5,
        last_error="HTTP 500",
    )
    session.add(delivery)
    session.commit()
    return delivery


def test_incident_listing_and_open_filter(
    client: TestClient, auth: dict[str, str], make_monitor, session: Session
) -> None:  # type: ignore[no-untyped-def]
    monitor = make_monitor()
    now = datetime.now(UTC)
    session.add(Incident(monitor_id=monitor.id, opened_at=now, resolved_at=now, cause="old"))
    session.add(Incident(monitor_id=monitor.id, opened_at=now, cause="current"))
    session.commit()

    assert len(client.get("/incidents", headers=auth).json()) == 2
    assert [i["cause"] for i in client.get("/incidents?open=true", headers=auth).json()] == [
        "current"
    ]
    assert [i["cause"] for i in client.get("/incidents?open=false", headers=auth).json()] == ["old"]
    assert len(client.get(f"/monitors/{monitor.id}/incidents", headers=auth).json()) == 2


def test_failed_delivery_can_be_retried_once(
    client: TestClient, auth: dict[str, str], make_monitor, session: Session
) -> None:  # type: ignore[no-untyped-def]
    delivery = _incident_with_delivery(session, make_monitor(), "failed")

    listed = client.get("/deliveries?status=failed", headers=auth).json()
    assert [d["id"] for d in listed] == [str(delivery.id)]

    retried = client.post(f"/deliveries/{delivery.id}/retry", headers=auth)
    assert retried.status_code == 200
    assert (retried.json()["status"], retried.json()["attempts"]) == ("pending", 0)

    # Már nem `failed`, ezért a második kérés ütközés – nem lehet duplán sorba tenni.
    again = client.post(f"/deliveries/{delivery.id}/retry", headers=auth)
    assert again.status_code == 409
    assert client.get("/deliveries?status=failed", headers=auth).json() == []
    assert client.get("/deliveries?status=bogus", headers=auth).status_code == 422


def test_retry_of_unknown_or_foreign_delivery_is_404(
    client: TestClient, auth: dict[str, str], make_monitor, session: Session, other_api_key: ApiKey
) -> None:  # type: ignore[no-untyped-def]
    delivery = _incident_with_delivery(session, make_monitor(), "failed")
    assert client.post(f"/deliveries/{uuid.uuid4()}/retry", headers=auth).status_code == 404
    foreign = client.post(f"/deliveries/{delivery.id}/retry", headers={"X-API-Key": OTHER_API_KEY})
    assert foreign.status_code == 404


def test_deleting_monitor_cascades_to_history(
    client: TestClient, auth: dict[str, str], make_monitor, session: Session
) -> None:  # type: ignore[no-untyped-def]
    monitor = make_monitor()
    _incident_with_delivery(session, monitor, "succeeded")
    assert client.delete(f"/monitors/{monitor.id}", headers=auth).status_code == 204
    assert session.execute(select(Incident)).first() is None
    assert session.execute(select(WebhookDelivery)).first() is None


def test_metrics_use_route_template_not_raw_path(
    client: TestClient, auth: dict[str, str], make_monitor
) -> None:  # type: ignore[no-untyped-def]
    monitor = make_monitor()
    client.get(f"/monitors/{monitor.id}", headers=auth)
    client.get("/this/path/does/not/exist")
    body = client.get("/metrics").text
    assert 'route="/monitors/{monitor_id}"' in body
    assert 'route="unmatched"' in body
    assert str(monitor.id) not in body
    assert "/this/path" not in body


def test_request_id_is_generated_or_propagated(client: TestClient) -> None:
    assert len(client.get("/healthz").headers["X-Request-ID"]) == 32
    echoed = client.get("/healthz", headers={"X-Request-ID": "trace-123"})
    assert echoed.headers["X-Request-ID"] == "trace-123"
    hostile = client.get("/healthz", headers={"X-Request-ID": "x" * 500})
    assert hostile.headers["X-Request-ID"] != "x" * 500


def test_cli_creates_working_key_and_stores_only_hash(
    client: TestClient, session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["create-api-key", "--name", "demo"]) == 0
    raw_key = capsys.readouterr().out.strip().splitlines()[-1]
    assert client.get("/monitors", headers={"X-API-Key": raw_key}).status_code == 200
    stored = session.execute(select(ApiKey)).scalar_one()
    assert stored.key_hash == cli.hash_key(raw_key)
    assert raw_key not in stored.key_hash


def test_bootstrap_key_is_idempotent(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    from orszem.core.config import get_settings

    assert cli.ensure_bootstrap_key() is False  # nincs beállítva → nem csinál semmit
    monkeypatch.setattr(get_settings(), "bootstrap_api_key", "bootstrap-value")
    assert cli.ensure_bootstrap_key() is True
    assert cli.ensure_bootstrap_key() is True
    assert len(session.execute(select(ApiKey)).scalars().all()) == 1
