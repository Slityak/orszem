# SLI-k és SLO-k

Az SLO-k azt rögzítik, mit ígér a rendszer a felhasználónak; az SLI-k azt, hogyan mérjük.
Az ablak **28 nap** (négy teljes hét, így a hét napjai egyenlő súllyal szerepelnek).
A demó-cluster csak rövid ideje fut, ezért a dashboardon az ablak választható (1 óra – 28 nap).

| SLI | Mit mér | SLO | Hibakeret 28 napra |
|---|---|---|---|
| **API-elérhetőség** | a nem-5xx válaszok aránya | ≥ 99,5% | a kérések 0,5%-a (folyamatos forgalomnál ≈ 3 óra 22 perc teljes kiesés) |
| **API-latencia** | a 300 ms-nál gyorsabb válaszok aránya | ≥ 95% | a kérések 5%-a lehet lassabb |
| **Ellenőrzési frissesség** | azon ellenőrzések aránya, amelyek az ütemezett időponthoz képest 5 másodpercen belül elindultak | ≥ 99% | az ellenőrzések 1%-a késhet |

A health- és metrika-végpontok (`/healthz`, `/readyz`, `/metrics`) nem számítanak bele:
ezeket a kubelet és a Prometheus hívja, a felhasználói élményről nem mondanak semmit, és
a sok gyors, sikeres kérés szépítené az arányokat.

## Definíciók (PromQL)

A `PrometheusRule` (`deploy/helm/orszem/templates/monitoring.yaml`) recording rule-ként
számolja őket, környezetenként (`by (namespace)`).

```promql
# API-elérhetőség (itt a hibaarányt rögzítjük; elérhetőség = 1 − hibaarány)
# (az `or … * 0` ág ad 0-t akkor, ha még egyetlen 5xx válasz sem volt – különben „nincs adat”)
orszem:http_error_ratio:rate5m =
    (  sum by (namespace) (rate(orszem_http_requests_total{route!~"/healthz|/readyz|/metrics",status=~"5.."}[5m]))
       or sum by (namespace) (rate(orszem_http_requests_total{route!~"/healthz|/readyz|/metrics"}[5m])) * 0 )
  / sum by (namespace) (rate(orszem_http_requests_total{route!~"/healthz|/readyz|/metrics"}[5m]))

# API-latencia: a 0,3 s-os histogram-bucket aránya
orszem:http_latency_good_ratio:rate5m =
    sum by (namespace) (rate(orszem_http_request_duration_seconds_bucket{route!~"…",le="0.3"}[5m]))
  / sum by (namespace) (rate(orszem_http_request_duration_seconds_count{route!~"…"}[5m]))

# Ellenőrzési frissesség: az 5 s-os bucket aránya
orszem:check_fresh_ratio:rate5m =
    sum by (namespace) (rate(orszem_check_lag_seconds_bucket{le="5.0"}[5m]))
  / sum by (namespace) (rate(orszem_check_lag_seconds_count[5m]))
```

A histogramok bucket-határai között szándékosan szerepel a 0,3 s és az 5 s
(`src/orszem/core/metrics.py`): az SLO-küszöbnek pontosan bucket-határra kell esnie,
különben az arány csak becsülhető lenne.

Ha nincs forgalom, a hányados nem definiált (NaN): nincs SLI-érték és nincs hamis riasztás.

## Miért ezek a célértékek?

- **Elérhetőség 99,5%:** a rendszer egy replikás adatbázissal fut (ADR-0010), ennél
  szigorúbb cél nem lenne őszinte: egy adatbázis-újraindulás önmagában percekig tart.
  A 99,5% havonta nagyjából 3 és fél óra kiesést enged, ami egy monitorozó eszköz
  API-jánál elfogadható – az ellenőrzések ettől függetlenül futnak tovább.
- **Latencia 300 ms / 95%:** az API interaktív, olvasásra használt végpontokból áll; a
  300 ms az a határ, ami alatt egy felület még azonnalinak hat. A terheléses teszt
  (20 VU) ennél jóval gyorsabb válaszokat mért, a cél tehát tartalékkal teljesül
  ([evidence](evidence/README.md)). A k6-teszt küszöbei ugyanezek a számok.
- **Frissesség 5 s / 99%:** ez az SLI azt méri, amit a rendszer valójában ígér – hogy az
  ellenőrzések időben lefutnak. A legrövidebb éles intervallum 10 másodperc; az 5
  másodperces késés ennek a fele, ennél nagyobb csúszás már torzítaná a kiesések
  észlelési idejét. Ez az SLI jelzi a worker vagy a scheduler kiesését és a sor
  torlódását is (lásd a worker-kiesés gyakorlatot).

## Riasztások

Többablakos **burn-rate** riasztás (Google SRE Workbook, „Alerting on SLOs”): nem a
pillanatnyi hibaarányra riasztunk, hanem arra, hogy a hibakeret milyen gyorsan fogy.

| Riasztás | Feltétel | Jelentés |
|---|---|---|
| `OrszemAvailabilityBurnRateFast` (critical) | hibaarány > 14,4 × 0,5% az 5 perces **és** az 1 órás ablakban, 2 percig | Ilyen ütemben a 28 napos keret ≈ 2 nap alatt elfogyna (1 óra alatt a keret 2%-a) – azonnali beavatkozás |
| `OrszemAvailabilityBurnRateSlow` (warning) | hibaarány > 6 × 0,5% a 30 perces **és** a 6 órás ablakban, 15 percig | A keret ≈ 5 nap alatt fogyna el – munkaidőben kezelendő |
| `OrszemCheckFreshnessBurnRate` (critical) | késő ellenőrzések aránya > 14,4 × 1% az 5 perces és az 1 órás ablakban | Áll a worker vagy a scheduler, vagy torlódik a sor |
| `OrszemWebhookDeadLettered` (warning) | 15 percen belül volt végleg sikertelen kézbesítés | Valaki nem kapta meg a riasztását → [runbook](runbooks/webhook-dlq.md) |
| `OrszemQueueBacklog` (warning) | a sorhossz 5 percig > 100 | A workerek nem győzik a munkát |

A két ablak szerepe: a hosszú ablak biztosítja, hogy a hiba érdemi (egyetlen rossz
kérés ne riasszon), a rövid pedig azt, hogy a riasztás a hiba megszűnése után gyorsan
elhallgasson. A riasztások az Alertmanagerbe futnak be; értesítési csatorna (e-mail,
chat) a helyi demóban nincs bekötve.

## Dashboard

`deploy/helm/orszem/dashboards/orszem.json` („Őrszem – áttekintés és SLO”), a chart
telepíti ConfigMapként:

- felső sor: a három SLI aktuális értéke és a **hátralévő hibakeret** a választott ablakra
  (1 = érintetlen, 0 = elfogyott, negatív = SLO-sértés);
- kérésráta útvonalanként, 5xx/4xx arány, p50/p95/p99 válaszidő;
- ellenőrzések ok/fail aránya, check-lag p50/p95, a figyelt célok válaszideje;
- nyitott incidensek, webhook-kézbesítések állapot szerint, sorhossz.
