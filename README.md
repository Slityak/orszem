# Őrszem

[![CI](https://github.com/Slityak/orszem/actions/workflows/ci.yml/badge.svg)](https://github.com/Slityak/orszem/actions/workflows/ci.yml)
[![Release](https://github.com/Slityak/orszem/actions/workflows/release.yml/badge.svg)](https://github.com/Slityak/orszem/actions/workflows/release.yml)

Az Őrszem egy uptime-monitor és riasztó szolgáltatás. API-n keresztül figyelendő URL-eket
(monitorokat) lehet felvenni; a rendszer ezeket időközönként HTTP-vel ellenőrzi, az
eredményt eltárolja, tartós hiba esetén incidenst nyit és webhookon riaszt, helyreálláskor
pedig lezárja az incidenst. A sikertelen webhookokat újrapróbálja, a végleg sikerteleneket
megőrzi (dead letter), és kérésre újraküldi.

Egyéni projektmunka az SZTE „Felhő és DevOps alapok gyak.” (IMN244L) tárgyához. A repó a
teljes szállítási láncot tartalmazza: alkalmazás, tesztek, CI, aláírt image, Helm chart,
GitOps, infrastruktúra kódként, megfigyelhetőség, helyreállítási gyakorlatok.

**Értékelőknek:** a [pontozási térkép](#12-pontozási-térkép) szempontonként megmutatja,
melyik fájl és melyik futási kimenet tartozik hozzá.

## Tartalom

1. [Mi ez](#őrszem) · 2. [Architektúra](#2-architektúra) · 3. [Előfeltételek](#3-előfeltételek) ·
4. [Gyorsindítás Compose-zal](#4-gyorsindítás-compose-zal) ·
5. [Kubernetes és GitOps](#5-kubernetes-és-gitops) ·
6. [A három felhasználói folyamat](#6-a-három-felhasználói-folyamat) ·
7. [Tesztek és CI](#7-tesztek-és-ci) ·
8. [Kiadás, előléptetés, rollback](#8-kiadás-előléptetés-rollback) ·
9. [Megfigyelhetőség és SLO](#9-megfigyelhetőség-és-slo) ·
10. [Helyreállítási runbookok](#10-helyreállítási-runbookok) ·
11. [Hivatkozások](#11-hivatkozások) · 12. [Pontozási térkép](#12-pontozási-térkép)

## 2. Architektúra

```mermaid
flowchart LR
    user([Felhasználó / kliens])
    subgraph orszem [Őrszem – egy image, több belépési pont]
        api[api<br/>FastAPI REST]
        scheduler[scheduler<br/>esedékes munka kiválasztása]
        worker[worker<br/>RQ: ellenőrzés + webhook]
    end
    pg[(PostgreSQL<br/>az igazság forrása)]
    redis[(Redis<br/>feladatsor)]
    target[[figyelt célok<br/>pl. demo-target]]
    hook[[webhook-fogadó<br/>pl. webhook-sink]]
    prom[(Prometheus + Grafana)]

    user -- "X-API-Key" --> api
    api --> pg
    scheduler -- "FOR UPDATE SKIP LOCKED + lease" --> pg
    scheduler -- enqueue --> redis
    redis --> worker
    worker -- "HTTP GET" --> target
    worker -- "eredmény, incidens, kézbesítés" --> pg
    worker -- "HTTP POST" --> hook
    prom -. "/metrics" .-> api
    prom -. "/metrics" .-> scheduler
    prom -. "/metrics" .-> worker
```

A fő tervezési döntés: **az adatbázis az igazság forrása, a Redis csak szállít.** Az
esedékes munkát a scheduler az adatbázisból választja ki (`FOR UPDATE SKIP LOCKED` + lease),
a webhook-újrapróbálás állapota is ott van. Ha a Redis vagy egy worker elvész, a munka nem
vész el – legfeljebb késik. Részletek, adatmodell, hibatűrés:
[docs/architecture.md](docs/architecture.md); a döntések indoklása: [docs/adr/](docs/adr/).

A repó felépítése:

| Mappa | Tartalom |
|---|---|
| [src/orszem/](src/orszem/) | Az alkalmazás: `api/`, `scheduler.py`, `worker.py`, `jobs/`, `domain/` (tiszta üzleti logika), `core/`, `demo/` |
| [migrations/](migrations/) | Alembic-migrációk |
| [tests/](tests/) | `unit/`, `integration/` (valódi PostgreSQL és Redis, testcontainers), `e2e/` (futó stack ellen) |
| [deploy/helm/orszem/](deploy/helm/orszem/) | Helm chart; `values-dev.yaml`, `values-prod.yaml` |
| [deploy/gitops/](deploy/gitops/) | Argo CD Application-ök |
| [infra/tofu/](infra/tofu/) | OpenTofu: kind cluster, Argo CD, monitoring, névterek, titkok |
| [infra/ansible/](infra/ansible/) | A fejlesztői gép eszközeinek telepítése |
| [.github/workflows/](.github/workflows/) | `ci.yml`, `release.yml` |
| [scripts/](scripts/), [loadtest/](loadtest/) | Gyakorlatok, előléptetés, terheléses teszt |
| [docs/](docs/) | Architektúra, ADR-ek, SLO, runbookok, postmortem, bizonyítékok, AI-napló |

## 3. Előfeltételek

Linux (vagy WSL2) Dockerrel. A szükséges eszközök és a kipróbált verziók:

| Eszköz | Verzió | Mihez kell |
|---|---|---|
| Docker + Compose plugin | 27+ | minden |
| uv | 0.13.13 | tesztek (a Python 3.12-t is ez telepíti) |
| make, git, curl, jq | – | minden (a `jq` csak a lenti curl-példákhoz) |
| kind / kubectl / helm | v0.31.0 / v1.35.0 / v3.19.4 | Kubernetes-út |
| OpenTofu | 1.11.2 | Kubernetes-út |
| k6 | v1.5.0 | terheléses teszt (a clusteren belüli futáshoz nem kell) |

Kézi telepítés helyett futtatható az Ansible playbook, amely mindezt pinnelt verzióval és
ellenőrzőösszeggel telepíti egy Ubuntu 24.04 gépre:

```bash
cd infra/ansible && ansible-playbook site.yml --ask-become-pass
```

A playbook idempotens; ezt a `make ansible-test` tiszta konténerben, kétszeri futtatással
ellenőrzi ([kimenet](docs/evidence/ansible-idempotency.txt)).

## 4. Gyorsindítás Compose-zal

```bash
git clone https://github.com/Slityak/orszem.git && cd orszem
cp .env.example .env      # csak dummy értékek; a .env nincs verziókezelve
make up                   # build, migráció, majd megvárja, hogy minden szolgáltatás healthy legyen
make e2e                  # a 3 felhasználói folyamat a futó stack ellen
```

Ezután az API a `http://127.0.0.1:8000` címen érhető el (Swagger UI: `/docs`), az API-kulcs
a `.env` `BOOTSTRAP_API_KEY` értéke. További célok: `make logs`, `make down`, `make help`.

Hogy ez egy friss clone-ból, a fejlesztői munkakönyvtár nélkül is működik, azt a
`make clean-room` ellenőrzi: [docs/evidence/clean-room.txt](docs/evidence/clean-room.txt).

A Compose-stack szolgáltatásai: `postgres`, `redis`, `migrate` (egyszer fut: séma +
bootstrap API-kulcs), `api`, `scheduler`, `worker`, valamint két demo-szolgáltatás:
`demo-target` (ki-be kapcsolható figyelt cél) és `webhook-sink` (hibára állítható
webhook-fogadó). Ezekkel a hibautak külső függőség nélkül kipróbálhatók.

## 5. Kubernetes és GitOps

A rétegek ([ADR-0008](docs/adr/0008-retegek-ansible-tofu-argocd.md)): az **Ansible** a gépet
készíti elő, az **OpenTofu** a clustert és a platformot (Argo CD, Prometheus, Grafana,
névterek, titkok), az **Argo CD** pedig a Gitből telepíti az alkalmazást.

```bash
make cluster     # kind cluster (1 control plane + 1 worker), Argo CD, kube-prometheus-stack,
                 # orszem-dev és orszem-prod névtér, generált titkok – kb. 5 perc
export KUBECONFIG=$PWD/infra/tofu/kubeconfig
make apps        # a két Argo CD Application (deploy/gitops/)
make status      # Argo-alkalmazások és podok állapota
```

Az Argo CD innentől a `main` ágat követi: a `deploy/helm/orszem` chartot a
`values-dev.yaml`, illetve a `values-prod.yaml` fájllal telepíti a két névtérbe,
automatikus szinkronnal (`prune` + `selfHeal`). A telepítés sorrendjét sync-hullámok
adják: adatbázis és Redis → migrációs Job → alkalmazás
([ADR-0006](docs/adr/0006-argo-cd-gitops.md)).

Elérés port-forwarddal:

```bash
# Őrszem API (dev)
kubectl -n orszem-dev port-forward svc/orszem-api 8000:8000
export API_KEY=$(kubectl -n orszem-dev get secret orszem-secrets -o jsonpath='{.data.BOOTSTRAP_API_KEY}' | base64 -d)

# Argo CD: https://localhost:8443, felhasználó: admin
kubectl -n argocd port-forward svc/argocd-server 8443:443
kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d

# Grafana: http://localhost:3000, felhasználó: admin; dashboard: „Őrszem”
kubectl -n monitoring port-forward svc/monitoring-grafana 3000:80
kubectl -n monitoring get secret monitoring-grafana -o jsonpath='{.data.admin-password}' | base64 -d

# Prometheus: http://localhost:9090
kubectl -n monitoring port-forward svc/monitoring-kube-prometheus-prometheus 9090:9090
```

A clusterben a demo-szolgáltatások neve `orszem-demo-target` és `orszem-webhook-sink`
(a monitor URL-je tehát `http://orszem-demo-target:8000/`).

**Titkok:** a Gitben nincs titok. Az adatbázis-jelszót és a bootstrap API-kulcsot az
OpenTofu generálja, és közvetlenül a clusterbe írja (`orszem-secrets`); az állapotfájl és a
kubeconfig gitignore-olt ([ADR-0007](docs/adr/0007-titkok-opentofu.md),
[docs/security.md](docs/security.md)).

**Forkból:** `make set-owner GH_OWNER=<felhasználó>` átírja a repó- és image-hivatkozásokat.

A környezetek különbségei:

| | `orszem-dev` | `orszem-prod` |
|---|---|---|
| Image | a `main` legutóbbi, CI-ban épített `sha-…` tagje (a CI írja át) | kiadott `v…` tag (előléptetéssel) |
| API | 1 replika, 0,5 CPU | 2 replika, 1 CPU, PodDisruptionBudget |
| Worker | 1 replika | 2 replika |
| Legkisebb ellenőrzési időköz | 1 s (gyors kipróbáláshoz) | 10 s |

A cluster pillanatnyi állapota kimenetként: [docs/evidence/cluster-state.txt](docs/evidence/cluster-state.txt).
Törlés: `make destroy`.

## 6. A három felhasználói folyamat

A példák a Compose-stackre vonatkoznak. Mindhárom folyamatot automatizált e2e teszt
ellenőrzi a CI-ban ([tests/e2e/test_flows.py](tests/e2e/test_flows.py)); a szekvenciaábrák
az [architektúra-dokumentumban](docs/architecture.md) vannak.

```bash
export API=http://127.0.0.1:8000 API_KEY=change-me    # a .env BOOTSTRAP_API_KEY értéke
```

### 1. folyamat – monitor felvétele és az állapot lekérdezése

```bash
# felvétel: 1 másodpercenként ellenőrizzen, 2 egymást követő hiba után nyisson incidenst
MONITOR=$(curl -fsS -X POST $API/monitors -H "X-API-Key: $API_KEY" -H 'Content-Type: application/json' \
  -d '{"name":"demo","url":"http://demo-target:8000/","interval_seconds":1,
       "failure_threshold":2,"webhook_url":"http://webhook-sink:8000/hooks"}' | jq -r .id)

curl -fsS $API/monitors/$MONITOR -H "X-API-Key: $API_KEY" | jq '{status, last_check}'   # status: "up"
curl -fsS "$API/monitors/$MONITOR/checks?limit=5" -H "X-API-Key: $API_KEY" | jq
```

Nem engedélyezett cél (pl. `http://169.254.169.254/`) felvételét az API `400`-zal
utasítja el – ez az SSRF-védelem ([ADR-0005](docs/adr/0005-ssrf-allowlist.md)).

### 2. folyamat – kiesés: incidens nyílik, webhook megy; helyreálláskor lezárul

```bash
curl -fsS -X POST http://127.0.0.1:8081/state -H 'Content-Type: application/json' -d '{"up":false}'
sleep 4
curl -fsS "$API/incidents?open=true" -H "X-API-Key: $API_KEY" | jq    # egy nyitott incidens
curl -fsS http://127.0.0.1:8082/hooks | jq '.[].event'                   # "incident.opened"

curl -fsS -X POST http://127.0.0.1:8081/state -H 'Content-Type: application/json' -d '{"up":true}'
sleep 3
curl -fsS $API/monitors/$MONITOR/incidents -H "X-API-Key: $API_KEY" | jq '.[0].resolved_at'
curl -fsS http://127.0.0.1:8082/hooks | jq '.[].event'                   # + "incident.resolved"
```

### 3. folyamat (hibaút) – a webhook-fogadó kiesik: újrapróbálás, dead letter, kézi újraküldés

```bash
curl -fsS -X POST http://127.0.0.1:8082/mode  -H 'Content-Type: application/json' -d '{"fail":true}'
curl -fsS -X POST http://127.0.0.1:8081/state -H 'Content-Type: application/json' -d '{"up":false}'
sleep 12    # 4 kísérlet exponenciális várakozással, utána a kézbesítés "failed"
DELIVERY=$(curl -fsS "$API/deliveries?status=failed" -H "X-API-Key: $API_KEY" | jq -r '.[0].id')

curl -fsS -X POST http://127.0.0.1:8082/mode -H 'Content-Type: application/json' -d '{"fail":false}'
curl -fsS -X POST $API/deliveries/$DELIVERY/retry -H "X-API-Key: $API_KEY" | jq '{status, attempts}'
sleep 2
curl -fsS "$API/deliveries?status=succeeded" -H "X-API-Key: $API_KEY" | jq '.[].id'
curl -fsS -X POST http://127.0.0.1:8081/state -H 'Content-Type: application/json' -d '{"up":true}'
```

A már sikeres kézbesítés újraküldése `409`. A kézbesítés legalább egyszeri
(at-least-once); a fogadó az `event` + `incident_id` páros alapján szűrheti a duplikátumot.
Ugyanez a folyamat a clusteren, mérésekkel: [docs/evidence/drill-webhook.txt](docs/evidence/drill-webhook.txt).

## 7. Tesztek és CI

```bash
make lint    # ruff (lint + formátum), mypy --strict
make test    # unit + integráció, coverage-dzsel (Docker kell: testcontainers)
make e2e     # a 3 folyamat a futó Compose-stack ellen
```

| Szint | Mit ellenőriz | Hol |
|---|---|---|
| Unit | incidens-állapotgép, backoff, SSRF-allowlist, webhook-payload, titkok kitakarása a naplóban | [tests/unit/](tests/unit/) |
| Integráció | migrációk, `SKIP LOCKED` párhuzamos ütemezés, incidens-folyamat, API, HTTP-feladatok – valódi PostgreSQL és Redis ellen | [tests/integration/](tests/integration/) |
| E2E | a 3 felhasználói folyamat a teljes, futó rendszeren | [tests/e2e/](tests/e2e/) |
| Terhelés | k6, az SLO-ból vett küszöbökkel | [loadtest/api-load.js](loadtest/api-load.js) |

A CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) minden pushra és pull requestre fut:

```mermaid
flowchart LR
    lint --> publish
    test --> publish
    secrets[secrets-scan<br/>gitleaks, teljes előzmény] --> publish
    chart[helm lint +<br/>kubeconform] --> publish
    e2e[e2e<br/>Compose-stack] --> publish
    subgraph publish [publish – csak a main ágon]
        direction LR
        build --> trivy[Trivy-kapu] --> push[push GHCR] --> sbom[SBOM] --> sign[cosign] --> bump[values-dev.yaml]
    end
```

A `publish` csak akkor fut, ha minden ellenőrzés zöld. Az image előbb helyben épül meg, a
Trivy átvizsgálja (javítható HIGH/CRITICAL esetén megáll), és **csak utána** kerül a
registrybe; ezután SBOM készül hozzá (SPDX), a cosign kulcs nélkül (GitHub OIDC) aláírja,
és az SBOM-ot tanúsítványként csatolja. Az utolsó lépés átírja a `values-dev.yaml`
image-tagjét – ezt az Argo CD telepíti a devbe.

Az aláírás bárki által ellenőrizhető:

```bash
cosign verify ghcr.io/slityak/orszem:v1.0.0 \
  --certificate-identity-regexp '^https://github.com/Slityak/orszem/\.github/workflows/(ci|release)\.yml@refs/(heads/main|tags/v.*)$' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

Kimenet: [docs/evidence/cosign-verify.txt](docs/evidence/cosign-verify.txt).

## 8. Kiadás, előléptetés, rollback

```mermaid
flowchart LR
    commit[commit a main ágon] --> ci[CI: image sha-…] --> dev[(orszem-dev)]
    dev --> tag[git tag v1.2.3] --> rel[Release workflow] --> pr[előléptető PR:<br/>values-prod.yaml] --> prod[(orszem-prod)]
```

- **Dev:** minden zöld `main`-commit image-e automatikusan kikerül.
- **Kiadás:** `git tag v1.2.3 && git push origin v1.2.3`. A
  [release workflow](.github/workflows/release.yml) nem épít újat: azt az image-et lépteti
  elő, amely a devben fut („build once, promote”). Ellenőrzi az aláírását, ráteszi a
  verziótaget, aláírja, GitHub Release-t készít az SBOM-mal, és pull requestet nyit, amely
  a `values-prod.yaml` tagjét átírja.
  A tag ne a CI `chore(deploy): … [skip ci]` commitjára mutasson: a GitHub a `[skip ci]`
  jelölésű commitra tett tag pushára sem indít workflow-t (kipróbálva, lásd az
  [AI-napló](docs/ai-usage.md) 19. sorát).
- **Prod:** a PR beolvasztása az emberi jóváhagyási pont; utána az Argo CD telepít.
  (A bot által nyitott PR CI-futását a GitHub jóváhagyásig visszatartja – lásd a
  [release-bizonyíték](docs/evidence/release-v1.0.0.txt) végét.)
  Kézi megfelelője: `make promote TAG=v1.2.3`.
- **Rollback:** `git revert` a hibás commitra – az Argo CD visszaállítja az előző
  állapotot. A Kubernetes közben védi a forgalmat: `maxUnavailable: 0` és readiness-próba
  mellett a hibás verzió podjai nem kapnak kérést.

Kipróbálva: egy szándékosan hibás release a devben 95 másodpercig élt, közben a 186
ellenőrző kérésből 0 volt sikertelen; a reverttől a helyreállásig 27 másodperc telt el
([kimenet](docs/evidence/drill-rollback.txt), [postmortem](docs/postmortem/2026-12-11-hibas-release-dev.md),
[runbook](docs/runbooks/rollback.md)).

## 9. Megfigyelhetőség és SLO

- **Metrikák:** mindhárom folyamat Prometheus-metrikákat ad (`/metrics`); a chart
  ServiceMonitort telepít. Az üzleti metrikák közül a legfontosabbak:
  `orszem_checks_total`, `orszem_check_schedule_lag_seconds`,
  `orszem_webhook_deliveries_total`, `orszem_open_incidents`, `orszem_queue_depth`.
- **Naplók:** strukturált JSON a szabványos kimenetre, `request_id`, `job_id`,
  `monitor_id` mezőkkel; a titkokat a naplózó kitakarja.
- **Dashboard:** [deploy/helm/orszem/dashboards/orszem.json](deploy/helm/orszem/dashboards/orszem.json) –
  a chart ConfigMapként telepíti, a Grafana magától betölti.
- **Riasztások:** [templates/monitoring.yaml](deploy/helm/orszem/templates/monitoring.yaml) –
  többablakos burn-rate riasztások az SLO-kra, valamint dead letter és sorhossz.

| SLI | SLO (28 nap) |
|---|---|
| API-elérhetőség: a nem-5xx válaszok aránya | ≥ 99,5% |
| API-latencia: a 300 ms-nál gyorsabb válaszok aránya | ≥ 95% |
| Ellenőrzési frissesség: az ütemezetthez képest 5 s-on belül elindult ellenőrzések aránya | ≥ 99% |

A definíciók, a hibakeret és a riasztási küszöbök levezetése: [docs/slo.md](docs/slo.md).

Terheléses teszt (20 virtuális felhasználó, 2 perc): a prod 130 kérés/s mellett 150 ms-os
p95-tel teljesíti a küszöböket; a szándékosan kicsire méretezett dev 25 kérés/s-nál
telítődik, és a latencia-küszöböt nem teljesíti. A teszt futtatása: `make load-k8s NS=orszem-prod`;
az értékelés: [docs/evidence/README.md](docs/evidence/README.md#terheléses-teszt-értékelés).

## 10. Helyreállítási runbookok

| Helyzet | Runbook | Gyakorlat | Mért eredmény |
|---|---|---|---|
| Hibás release | [rollback.md](docs/runbooks/rollback.md) | `make drill-rollback`, `make drill-argocd` | 0 sikertelen kérés; helyreállás 27 s ([kimenet](docs/evidence/drill-rollback.txt)) |
| Adatvesztés | [db-restore.md](docs/runbooks/db-restore.md) | `make drill-restore` | RTO 5,8 s; csak a mentés utáni adat veszett el ([kimenet](docs/evidence/drill-restore.txt)) |
| Webhook-fogadó kiesése | [webhook-dlq.md](docs/runbooks/webhook-dlq.md) | `make drill-webhook` | 4 kísérlet után dead letter; újraküldés 1,1 s ([kimenet](docs/evidence/drill-webhook.txt)) |
| Worker kiesése | – (magától helyreáll) | `make drill-worker` | 14,3 s kimaradás, adatvesztés nincs ([kimenet](docs/evidence/drill-worker.txt)) |

A mentést a chart `pg_dump` CronJobja készíti külön kötetre
([ADR-0010](docs/adr/0010-postgres-statefulset-pg-dump.md)).

## 11. Hivatkozások

- [Architektúra](docs/architecture.md) – komponensek, adatmodell, a 3 folyamat, hibatűrés
- [Döntési napló (ADR 0001–0010)](docs/adr/README.md)
- [SLI/SLO](docs/slo.md) · [Biztonság és titokkezelés](docs/security.md)
- [Runbookok](docs/runbooks/) · [Postmortem](docs/postmortem/2026-12-11-hibas-release-dev.md)
- [Bizonyítékok](docs/evidence/README.md) – minden gyakorlat és mérés kimenete
- [AI-használat](docs/ai-usage.md) – mit javasolt az AI, mit fogadtam el, és hogyan ellenőriztem

## 12. Pontozási térkép

| Értékelési szempont | Pont | Hol teljesül | Bizonyíték |
|---|---|---|---|
| Egy főre méretezett, érdemi rendszer, indokolt architektúra | 5 | [src/orszem/](src/orszem/), [architecture.md](docs/architecture.md), [ADR 0001–0010](docs/adr/README.md). API + tartós tárolás + ütemezett háttérfeldolgozás + webhook-integráció; 3 folyamat, ebből egy hibaút ([6. fejezet](#6-a-három-felhasználói-folyamat)) | [tests/e2e/test_flows.py](tests/e2e/test_flows.py) |
| Reprodukálható helyi környezet, áttekinthető repo | 5 | [docker-compose.yml](docker-compose.yml), [Makefile](Makefile), [.env.example](.env.example), [Dockerfile](Dockerfile), [uv.lock](uv.lock) | [clean-room.txt](docs/evidence/clean-room.txt) |
| Automatizált tesztek és CI | 9 | [tests/](tests/) (unit, integráció, e2e), [ci.yml](.github/workflows/ci.yml), [.pre-commit-config.yaml](.pre-commit-config.yaml), [loadtest/](loadtest/) | [CI-futások](https://github.com/Slityak/orszem/actions/workflows/ci.yml), [k6-eredmények](docs/evidence/README.md#terheléses-teszt-értékelés) |
| Artifactkezelés, biztonsági vizsgálat, SBOM, titokkezelés | 7 | `publish` job a [ci.yml](.github/workflows/ci.yml)-ben (GHCR, Trivy-kapu, Syft SBOM, cosign), [release.yml](.github/workflows/release.yml), gitleaks a CI-ban és pre-commitban, [security.md](docs/security.md), [ADR-0007](docs/adr/0007-titkok-opentofu.md) | [cosign-verify.txt](docs/evidence/cosign-verify.txt), [trivy-before-base-upgrade.txt](docs/evidence/trivy-before-base-upgrade.txt), [code-scanning.txt](docs/evidence/code-scanning.txt), [image a GHCR-ben](https://github.com/Slityak/orszem/pkgs/container/orszem) |
| Deklaratív telepítés, elkülönített környezetek, verzióváltás, rollback | 9 | [Helm chart](deploy/helm/orszem/), [values-dev.yaml](deploy/helm/orszem/values-dev.yaml), [values-prod.yaml](deploy/helm/orszem/values-prod.yaml), [migrate-job.yaml](deploy/helm/orszem/templates/migrate-job.yaml), [rollback runbook](docs/runbooks/rollback.md) | [cluster-state.txt](docs/evidence/cluster-state.txt), [drill-rollback.txt](docs/evidence/drill-rollback.txt), [argocd-emergency-rollback.txt](docs/evidence/argocd-emergency-rollback.txt) |
| CD/GitOps | 5 | [deploy/gitops/](deploy/gitops/) (Argo CD, auto-sync), a CI tagfrissítése, [release.yml](.github/workflows/release.yml) + [promote.sh](scripts/promote.sh), [ADR-0006](docs/adr/0006-argo-cd-gitops.md) | A Git-előzmény `chore(deploy): …` commitjai; Argo-history a [cluster-state.txt](docs/evidence/cluster-state.txt)-ben |
| IaC és konfigurációkezelés | 5 | [infra/tofu/](infra/tofu/) (cluster, platform, névterek, titkok), [infra/ansible/](infra/ansible/) (eszközök), [ADR-0008](docs/adr/0008-retegek-ansible-tofu-argocd.md) | [ansible-idempotency.txt](docs/evidence/ansible-idempotency.txt), [cluster-state.txt](docs/evidence/cluster-state.txt) |
| Metrikák, naplózás, dashboard, SLI/SLO | 7 | [metrics.py](src/orszem/core/metrics.py), [logging.py](src/orszem/core/logging.py), [dashboard](deploy/helm/orszem/dashboards/orszem.json), [monitoring.yaml](deploy/helm/orszem/templates/monitoring.yaml) (ServiceMonitor, recording rule-ok, burn-rate riasztások), [slo.md](docs/slo.md), [ADR-0009](docs/adr/0009-megfigyelhetoseg.md) | [cluster-state.txt](docs/evidence/cluster-state.txt) (scrape-célok, SLI-értékek, naplóminták), [Grafana-képek](docs/evidence/README.md#képernyőképek), [k6-eredmények](docs/evidence/README.md) |
| Megbízhatósági és helyreállítási bizonyítékok | 4 | [runbookok](docs/runbooks/), gyakorlat-szkriptek a [scripts/](scripts/) mappában, [postmortem](docs/postmortem/2026-12-11-hibas-release-dev.md) | [drill-rollback](docs/evidence/drill-rollback.txt), [drill-restore](docs/evidence/drill-restore.txt) (RTO/RPO), [drill-webhook](docs/evidence/drill-webhook.txt), [drill-worker](docs/evidence/drill-worker.txt) |
| Az AI-munkafolyamat szakmai ellenőrzése | 4 | [ai-usage.md](docs/ai-usage.md): 23 bejegyzés, ebből 19 módosított vagy elutasított javaslat, mindegyik konkrét ellenőrzéssel | A naplóban hivatkozott tesztek és kimenetek |

### Ismert korlátok

Ezek tudatos, egy főre méretezett döntések; az indoklás az ADR-ekben van.

- A PostgreSQL és a Redis egy-egy replikával fut; a magas rendelkezésre állás helyett
  mentés és kipróbált visszaállítás van (ADR-0010).
- Nincs központi naplógyűjtés (pl. Loki): a naplók strukturáltak, de `kubectl logs`-szal
  olvashatók (ADR-0009).
- A kind cluster helyi; felhős cluster és valódi DNS/TLS nincs (ADR-0004).
- Az SSRF-védelem a DNS-rebinding ellen nem teljes (ADR-0005).
- A dev környezet a terheléses teszt latencia-küszöbét nem teljesíti (kapacitás, nem hiba).
