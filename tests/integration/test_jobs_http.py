"""A jobok kimenő HTTP-hívásai egy helyi tesztszerver ellen (allowlist + timeout + státusz)."""

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from orszem.core.config import get_settings
from orszem.core.models import CheckResult, Monitor
from orszem.jobs import checks, webhooks

received: list[tuple[str, bytes]] = []


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        status = {"/ok": 200, "/down": 503, "/redirect": 302}.get(self.path, 404)
        self.send_response(status)
        if status == 302:
            self.send_header("Location", "http://169.254.169.254/")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        received.append((self.headers.get("X-Orszem-Event", ""), body))
        self.send_response(500 if self.path == "/broken" else 200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture
def base_url(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    # A loopback alapból tiltott; a teszt idejére az allowlist engedi.
    monkeypatch.setattr(get_settings(), "target_allowlist", r"^127\.0\.0\.1$")
    received.clear()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def test_probe_classifies_responses(base_url: str) -> None:
    assert checks.probe(f"{base_url}/ok", 2).ok is True
    down = checks.probe(f"{base_url}/down", 2)
    assert (down.ok, down.status_code) == (False, 503)
    # Az átirányítást nem követjük: 3xx sikeres válasz, de a Location-re nem megyünk rá.
    assert checks.probe(f"{base_url}/redirect", 2).status_code == 302


def test_probe_reports_connection_errors_and_blocked_targets(base_url: str) -> None:
    refused = checks.probe("http://127.0.0.1:1/", 1)
    assert refused.ok is False
    assert refused.status_code is None
    assert "Connect" in str(refused.error)
    blocked = checks.probe("http://10.0.0.1/", 1)
    assert blocked.ok is False
    assert "target not allowed" in str(blocked.error)


def test_send_posts_payload_with_event_header(base_url: str) -> None:
    assert webhooks.send(f"{base_url}/hooks", "incident.opened", {"a": 1}) is None
    assert received == [("incident.opened", b'{"a":1}')]
    assert webhooks.send(f"{base_url}/broken", "incident.opened", {}) == "HTTP 500"
    assert "target not allowed" in str(webhooks.send("http://10.0.0.1/", "incident.opened", {}))
    assert "Connect" in str(webhooks.send("http://127.0.0.1:1/", "incident.opened", {}))


def test_run_check_stores_result_and_updates_monitor(
    base_url: str,
    make_monitor,  # type: ignore[no-untyped-def]
    session: Session,
) -> None:
    monitor = make_monitor(url=f"{base_url}/ok")
    checks.run_check(str(monitor.id), "2026-12-09T12:00:00+00:00")
    result = session.execute(select(CheckResult)).scalar_one()
    assert (result.ok, result.status_code) == (True, 200)
    session.refresh(monitor)
    assert monitor.status == "up"


def test_run_check_skips_disabled_monitor(
    base_url: str,
    make_monitor,  # type: ignore[no-untyped-def]
    session: Session,
) -> None:
    monitor = make_monitor(url=f"{base_url}/ok", enabled=False)
    checks.run_check(str(monitor.id), "2026-12-09T12:00:00+00:00")
    assert session.execute(select(CheckResult)).first() is None
    assert session.get(Monitor, monitor.id) is not None
