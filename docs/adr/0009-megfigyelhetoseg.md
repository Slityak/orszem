# ADR-0009: kube-prometheus-stack és structlog JSON-naplók

**Állapot:** elfogadva

## Kontextus
Tudni kell, hogy a rendszer teljesíti-e, amit ígér (SLO), és hiba esetén gyorsan meg kell
találni az okot. Ehhez metrikák, strukturált naplók, dashboard és riasztások kellenek.

## Döntés
- **kube-prometheus-stack** (OpenTofu telepíti): Prometheus, Alertmanager és Grafana egy
  csomagban, operátorral. Az Őrszem chartja `ServiceMonitor`-t, `PrometheusRule`-t és
  dashboard-ConfigMapet ad hozzá – a megfigyelhetőség a telepítés része, verziózva.
- **Metrikák** a `prometheus_client`-tel (`core/metrics.py`): kérésszám és válaszidő
  útvonal-sablononként, ellenőrzések kimenetele, ütemezési késés (check-lag), nyitott
  incidensek, webhook-kézbesítések állapot szerint, sorhossz.
- **SLI/SLO és burn-rate riasztás:** [slo.md](../slo.md).
- **Naplók:** structlog, JSON a stdout-ra. Kötelező mezők: `timestamp`, `level`, `event`,
  `service`; kéréseknél `request_id` (a válasz `X-Request-ID` fejlécében is), feladatoknál
  `job_id` és `monitor_id`. Az ismert titokmezőket a naplózó maszkolja.

## Következmények
- **Kardinalitás:** a HTTP-metrikák labelje az útvonal-sablon (`/monitors/{monitor_id}`),
  nem a nyers path, és sem monitor-azonosító, sem URL nem label. A nyers path minden
  azonosítóra új idősort nyitna. Teszt:
  `test_metrics_use_route_template_not_raw_path`.
- **A ServiceMonitor-buktató:** a kube-prometheus-stack alapból csak a saját
  Helm-release labeljét viselő ServiceMonitorokat veszi fel; a
  `serviceMonitorSelectorNilUsesHelmValues: false` (és a rule megfelelője) nélkül a mi
  objektumainkat a Prometheus némán figyelmen kívül hagyná (`infra/tofu/values/monitoring.yaml`).
- A worker és a scheduler saját ops-porton (9100) adja a `/metrics`, `/healthz`, `/readyz`
  végpontokat; a `/healthz` a fő ciklus szívverését nézi.
- A dashboard egy példányban települ (a dev chartból), környezetválasztó változóval,
  mert a dashboard uid-je clusterszinten egyedi.

## Elvetett alternatívák
- **Loki a naplók gyűjtésére:** hasznos lenne (naplók és metrikák egy felületen), de
  időhiány miatt kimaradt. A naplók így is strukturáltak, és `kubectl logs` / `docker
  compose logs` kimenetén `jq`-val szűrhetők (pl. `request_id` szerint); a Loki később
  kódmódosítás nélkül hozzáadható.
- **Elosztott nyomkövetés (OpenTelemetry):** a `request_id` és a `job_id` a naplókban
  ennél a méretnél elég a kérések követéséhez.
- **Saját Prometheus-telepítés kézi konfigurációval:** a ServiceMonitor/PrometheusRule
  CRD-k nélkül a scrape- és szabálykonfiguráció elválna az alkalmazás chartjától.
