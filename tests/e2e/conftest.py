"""E2E tesztek a futó stack ellen. Minden cím és kulcs környezeti változóból jön.

Compose-ban a `make e2e` a .env-ből tölti be őket; K8s ellen a BASE_URL-t és társait
port-forwardra lehet állítani (lásd README).
"""

import os
import time
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest

BASE_URL = os.environ.get("BASE_URL", f"http://127.0.0.1:{os.environ.get('API_PORT', '8000')}")
TARGET_URL = os.environ.get(
    "TARGET_URL", f"http://127.0.0.1:{os.environ.get('TARGET_PORT', '8081')}"
)
SINK_URL = os.environ.get("SINK_URL", f"http://127.0.0.1:{os.environ.get('SINK_PORT', '8082')}")
# Ahogy az Őrszem a hálózaton belülről látja a demo-szolgáltatásokat.
MONITOR_TARGET_URL = os.environ.get("MONITOR_TARGET_URL", "http://demo-target:8000/")
MONITOR_WEBHOOK_URL = os.environ.get("MONITOR_WEBHOOK_URL", "http://webhook-sink:8000/hooks")
API_KEY = os.environ.get("ORSZEM_API_KEY") or os.environ.get("BOOTSTRAP_API_KEY", "")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "/e2e/" in str(item.fspath):
            item.add_marker(pytest.mark.e2e)


def wait_for[T](
    probe: Callable[[], T | None], description: str, timeout: float = 60.0, interval: float = 0.3
) -> T:
    """Addig hívja a `probe`-ot, amíg az nem ad vissza igaz értéket; időtúllépéskor elbukik."""
    deadline = time.monotonic() + timeout
    last: Any = None
    while time.monotonic() < deadline:
        last = probe()
        if last:
            return last
        time.sleep(interval)
    pytest.fail(f"időtúllépés ({timeout:.0f} s): {description}; utolsó érték: {last!r}")


@pytest.fixture(scope="session")
def api() -> Iterator[httpx.Client]:
    if not API_KEY:
        pytest.fail("állítsd be az ORSZEM_API_KEY vagy a BOOTSTRAP_API_KEY változót")
    with httpx.Client(base_url=BASE_URL, headers={"X-API-Key": API_KEY}, timeout=10) as client:
        yield client


@pytest.fixture(scope="session")
def target() -> Iterator[httpx.Client]:
    with httpx.Client(base_url=TARGET_URL, timeout=10) as client:
        yield client


@pytest.fixture(scope="session")
def sink() -> Iterator[httpx.Client]:
    with httpx.Client(base_url=SINK_URL, timeout=10) as client:
        yield client


@pytest.fixture(autouse=True)
def healthy_demo_services(target: httpx.Client, sink: httpx.Client) -> Iterator[None]:
    """Minden teszt ismert állapotból indul, és azt is hagyja maga után."""

    def reset() -> None:
        target.post("/state", json={"up": True}).raise_for_status()
        sink.post("/mode", json={"fail": False}).raise_for_status()

    reset()
    yield
    reset()


@pytest.fixture
def monitor(api: httpx.Client) -> Iterator[dict[str, Any]]:
    response = api.post(
        "/monitors",
        json={
            "name": f"e2e-{uuid.uuid4().hex[:8]}",
            "url": MONITOR_TARGET_URL,
            "interval_seconds": 1,
            "timeout_seconds": 2,
            "failure_threshold": 2,
            "webhook_url": MONITOR_WEBHOOK_URL,
        },
    )
    assert response.status_code == 201, response.text
    created: dict[str, Any] = response.json()
    yield created
    api.delete(f"/monitors/{created['id']}")


def hooks_for(sink: httpx.Client, monitor_id: str, event: str) -> list[dict[str, Any]]:
    return [
        hook
        for hook in sink.get("/hooks").json()
        if hook["event"] == event and hook["body"]["monitor"]["id"] == monitor_id
    ]
