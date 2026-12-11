import json
import time
import urllib.error
import urllib.request

import pytest

from orszem.core.logging import REDACTED, configure_logging, get_logger, redact_secrets
from orszem.core.ops_server import Heartbeat, start_ops_server


def test_secret_fields_are_masked() -> None:
    event = redact_secrets(
        None,
        "info",
        {
            "event": "x",
            "X-API-Key": "s3cr3t",
            "password": "pw",
            "headers": {"x-api-key": "s3cr3t", "accept": "*/*"},
        },
    )
    assert event["X-API-Key"] == REDACTED
    assert event["password"] == REDACTED
    assert event["headers"] == {"x-api-key": REDACTED, "accept": "*/*"}
    assert event["event"] == "x"


def test_log_line_is_json_with_required_fields(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("unit-test", "INFO")
    get_logger("t").info("something_happened", monitor_id="m-1", api_key="s3cr3t")
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line["event"] == "something_happened"
    assert line["service"] == "unit-test"
    assert line["level"] == "info"
    assert line["monitor_id"] == "m-1"
    assert line["api_key"] == REDACTED
    assert "timestamp" in line


def _get(port: int, path: str) -> int:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=2) as response:
            return int(response.status)
    except urllib.error.HTTPError as exc:
        return exc.code


def test_ops_server_reports_stalled_main_loop() -> None:
    heartbeat = Heartbeat(max_age_seconds=0.2)
    server = start_ops_server(0, heartbeat)
    port = server.server_address[1]
    try:
        assert _get(port, "/healthz") == 200
        assert _get(port, "/metrics") == 200
        assert _get(port, "/nope") == 404
        time.sleep(0.3)
        assert _get(port, "/healthz") == 503
        heartbeat.beat()
        assert _get(port, "/readyz") == 200
    finally:
        server.shutdown()


def test_idle_worker_heartbeats_well_within_liveness_window() -> None:
    """Regresszió: az RQ alap TTL-jével (420 s) a tétlen worker ~7 percig nem adott
    életjelet, a liveness-ellenőrzés pedig beragadtnak látta."""
    from orszem.core.config import Settings
    from orszem.worker import WORKER_TTL_SECONDS

    idle_heartbeat_interval = max(1, WORKER_TTL_SECONDS - 15)  # az RQ dequeue_timeout-ja
    assert idle_heartbeat_interval * 2 <= Settings().heartbeat_max_age_seconds
