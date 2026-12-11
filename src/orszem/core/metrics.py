"""Prometheus-metrikák. Szándékosan nincs monitor_id vagy URL label (kardinalitás)."""

from prometheus_client import Counter, Gauge, Histogram

HTTP_REQUESTS = Counter(
    "orszem_http_requests_total",
    "HTTP-kérések száma",
    ["method", "route", "status"],
)
# A 0.3 s-os bucket a latencia-SLO küszöbe (docs/slo.md), ezért kötelezően szerepel.
HTTP_DURATION = Histogram(
    "orszem_http_request_duration_seconds",
    "HTTP-kérések válaszideje",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 1.0, 2.5, 5.0),
)
CHECKS = Counter("orszem_checks_total", "Lefutott ellenőrzések", ["result"])
# Az 5 s-os bucket a frissesség-SLO küszöbe.
CHECK_LAG = Histogram(
    "orszem_check_lag_seconds",
    "Az ellenőrzés tényleges kezdése mínusz az ütemezett időpont",
    buckets=(0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0, 60.0, 300.0),
)
CHECK_LATENCY = Histogram(
    "orszem_check_latency_seconds",
    "A megfigyelt cél válaszideje",
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)
INCIDENTS_OPEN = Gauge("orszem_incidents_open", "Nyitott incidensek száma")
WEBHOOK_DELIVERIES = Counter(
    "orszem_webhook_deliveries_total", "Webhook-kézbesítési kísérletek kimenetele", ["status"]
)
QUEUE_DEPTH = Gauge("orszem_queue_depth", "Várakozó feladatok száma", ["queue"])

# A label-kombinációkat előre létrehozzuk, hogy a rate() az első esemény előtt is 0-t adjon.
for _result in ("ok", "fail"):
    CHECKS.labels(result=_result)
for _status in ("succeeded", "retry", "failed"):
    WEBHOOK_DELIVERIES.labels(status=_status)
