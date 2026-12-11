"""A három dokumentált felhasználói folyamat (docs/architecture.md), a futó rendszer ellen."""

from typing import Any

import httpx

from tests.e2e.conftest import hooks_for, wait_for


def get_monitor(api: httpx.Client, monitor_id: str) -> dict[str, Any]:
    response = api.get(f"/monitors/{monitor_id}")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def wait_for_status(api: httpx.Client, monitor_id: str, status: str) -> dict[str, Any]:
    return wait_for(
        lambda: (m := get_monitor(api, monitor_id))["status"] == status and m,
        f"a monitor állapota legyen {status}",
    )


def test_flow_1_create_monitor_and_read_status(api: httpx.Client, monitor: dict[str, Any]) -> None:
    """1. folyamat: monitor felvétele, majd az állapot és az előzmények lekérdezése."""
    assert monitor["status"] == "unknown"

    detail = wait_for_status(api, monitor["id"], "up")
    assert detail["last_check"]["ok"] is True
    assert detail["last_check"]["status_code"] == 200
    assert detail["uptime_24h_percent"] == 100.0

    checks = wait_for(
        lambda: len(c := api.get(f"/monitors/{monitor['id']}/checks?limit=10").json()) >= 2 and c,
        "legalább két ellenőrzés fusson le",
    )
    assert all(check["ok"] for check in checks)
    assert monitor["id"] in [m["id"] for m in api.get("/monitors").json()]
    assert api.get(f"/monitors/{monitor['id']}/incidents").json() == []


def test_flow_2_outage_opens_incident_and_recovery_resolves_it(
    api: httpx.Client, target: httpx.Client, sink: httpx.Client, monitor: dict[str, Any]
) -> None:
    """2. folyamat: kiesés → incidens + `incident.opened`; helyreállás → `incident.resolved`."""
    monitor_id = monitor["id"]
    wait_for_status(api, monitor_id, "up")

    target.post("/state", json={"up": False}).raise_for_status()
    wait_for_status(api, monitor_id, "down")
    opened = wait_for(
        lambda: hooks_for(sink, monitor_id, "incident.opened"), "érkezzen incident.opened webhook"
    )
    assert len(opened) == 1
    assert opened[0]["body"]["cause"] == "HTTP 503"
    assert opened[0]["body"]["resolved_at"] is None

    open_incidents = [
        i for i in api.get("/incidents?open=true").json() if i["monitor_id"] == monitor_id
    ]
    assert len(open_incidents) == 1
    assert open_incidents[0]["id"] == opened[0]["body"]["incident_id"]

    target.post("/state", json={"up": True}).raise_for_status()
    wait_for_status(api, monitor_id, "up")
    resolved = wait_for(
        lambda: hooks_for(sink, monitor_id, "incident.resolved"),
        "érkezzen incident.resolved webhook",
    )
    assert resolved[0]["body"]["incident_id"] == open_incidents[0]["id"]
    assert resolved[0]["body"]["resolved_at"] is not None

    incidents = api.get(f"/monitors/{monitor_id}/incidents").json()
    assert len(incidents) == 1  # a hosszabb kiesés alatt sem nyílt második incidens
    assert incidents[0]["resolved_at"] is not None
    assert len(hooks_for(sink, monitor_id, "incident.opened")) == 1


def test_flow_3_failed_webhook_is_dead_lettered_and_can_be_redelivered(
    api: httpx.Client, target: httpx.Client, sink: httpx.Client, monitor: dict[str, Any]
) -> None:
    """3. folyamat (hiba- és helyreállítási út): a fogadó kiesik → újrapróbálások → `failed`;
    a fogadó helyreáll → kézi retry → `succeeded`."""
    monitor_id = monitor["id"]
    wait_for_status(api, monitor_id, "up")

    def deliveries(status: str) -> list[dict[str, Any]]:
        response = api.get(f"/deliveries?status={status}")
        assert response.status_code == 200, response.text
        return [d for d in response.json() if d["payload"]["monitor"]["id"] == monitor_id]

    sink.post("/mode", json={"fail": True}).raise_for_status()
    target.post("/state", json={"up": False}).raise_for_status()
    wait_for_status(api, monitor_id, "down")

    failed = wait_for(lambda: deliveries("failed"), "a kézbesítés kerüljön failed állapotba")[0]
    assert failed["event"] == "incident.opened"
    assert failed["attempts"] >= 2  # tényleg újrapróbálta, mielőtt feladta
    assert failed["last_error"] == "HTTP 500"
    assert hooks_for(sink, monitor_id, "incident.opened") == []

    # Amíg a fogadó nem állt helyre, a failed kézbesítés magától nem indul újra.
    sink.post("/mode", json={"fail": False}).raise_for_status()
    retried = api.post(f"/deliveries/{failed['id']}/retry")
    assert retried.status_code == 200, retried.text
    assert (retried.json()["status"], retried.json()["attempts"]) == ("pending", 0)

    wait_for(
        lambda: [d for d in deliveries("succeeded") if d["id"] == failed["id"]],
        "az újraküldött kézbesítés legyen succeeded",
    )
    received = hooks_for(sink, monitor_id, "incident.opened")
    assert len(received) == 1
    assert received[0]["body"]["incident_id"] == failed["incident_id"]
    assert api.post(f"/deliveries/{failed['id']}/retry").status_code == 409
